"""Sandbox abstractions, virtual path mapping, and shared host-filesystem helpers."""

from __future__ import annotations

import os
import re
import shutil
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from pydantic import BaseModel

VIRTUAL_WORKSPACE: Final[str] = "/mnt/workspace"
VIRTUAL_UPLOADS: Final[str] = "/mnt/uploads"
VIRTUAL_OUTPUTS: Final[str] = "/mnt/outputs"

VIRTUAL_ROOT_TO_SUBDIR: Final[dict[str, str]] = {
    VIRTUAL_WORKSPACE: "workspace",
    VIRTUAL_UPLOADS: "uploads",
    VIRTUAL_OUTPUTS: "outputs",
}

THREAD_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_WINDOWS_DRIVE_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z]:")
_WINDOWS_RESERVED_DEVICE_NAMES: Final[frozenset[str]] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


class SandboxSecurityError(ValueError):
    """Raised when a sandbox path or thread identifier violates isolation boundaries."""


class CommandResult(BaseModel):
    """Structured output returned by sandbox command execution."""

    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    truncated: bool = False


class FileEntry(BaseModel):
    """Metadata describing a file or directory inside a sandbox virtual root."""

    name: str
    virtual_path: str
    size: int
    is_dir: bool
    modified_at: str


class VirtualPathMapper:
    """Maps sandbox virtual paths (/mnt/{workspace,uploads,outputs}) to isolated host paths.

    Security invariants enforced:
    - `thread_id` must strictly match `^[a-zA-Z0-9_-]{1,64}$`.
    - Virtual paths must reside within `/mnt/workspace`, `/mnt/uploads`, or `/mnt/outputs`.
    - `..` traversal segments, NUL bytes, colon/drive/ADS segments, and Windows reserved device
      names are rejected.
    - Existing symlinks and resolved paths must remain strictly inside the thread's virtual root.
    """

    def __init__(self, workspace_root: str | Path) -> None:
        self.workspace_root = Path(workspace_root).resolve()

    def validate_thread_id(self, thread_id: str) -> str:
        """Validate thread_id contains only safe characters (alphanumeric, '-', '_')."""
        if not isinstance(thread_id, str) or not THREAD_ID_PATTERN.match(thread_id):
            raise SandboxSecurityError(
                f"Invalid thread_id '{thread_id}': must match ^[a-zA-Z0-9_-]{{1,64}}$"
            )
        return thread_id

    def thread_root(self, thread_id: str) -> Path:
        """Return the resolved host root directory for a thread."""
        safe_tid = self.validate_thread_id(thread_id)
        root = (self.workspace_root / safe_tid).resolve()
        if not root.is_relative_to(self.workspace_root) or root == self.workspace_root:
            raise SandboxSecurityError(f"Thread root escaped workspace_root for '{safe_tid}'")
        return root

    def ensure_thread_dirs(self, thread_id: str) -> dict[str, Path]:
        """Create and return host directories for /mnt/workspace, /mnt/uploads, /mnt/outputs."""
        t_root = self.thread_root(thread_id)
        dirs: dict[str, Path] = {}
        for vroot, subdir in VIRTUAL_ROOT_TO_SUBDIR.items():
            host_dir = t_root / subdir
            host_dir.mkdir(parents=True, exist_ok=True)
            resolved_dir = host_dir.resolve()
            if not resolved_dir.is_relative_to(t_root):
                raise SandboxSecurityError(f"Virtual root '{vroot}' resolved outside thread root")
            dirs[vroot] = resolved_dir
        return dirs

    @staticmethod
    def _validate_path_segments(parts: list[str], original_path: str) -> None:
        for part in parts:
            if not part or part == ".":
                continue
            if part == "..":
                raise SandboxSecurityError(f"Path traversal '..' is forbidden: '{original_path}'")
            if ":" in part:
                raise SandboxSecurityError(
                    f"Colon/drive/ADS path segment is forbidden: '{original_path}'"
                )
            base_stem = part.split(".", 1)[0].rstrip(" ").upper()
            if base_stem in _WINDOWS_RESERVED_DEVICE_NAMES:
                raise SandboxSecurityError(
                    f"Reserved device name '{part}' is forbidden: '{original_path}'"
                )

    def normalize_virtual_path(self, virtual_path: str) -> str:
        """Validate and normalize a virtual path into canonical POSIX form."""
        if not isinstance(virtual_path, str) or not virtual_path.strip():
            raise SandboxSecurityError("Virtual path must be a non-empty string")
        if "\x00" in virtual_path:
            raise SandboxSecurityError("Virtual path must not contain NUL bytes")

        raw = virtual_path.strip()
        if _WINDOWS_DRIVE_RE.match(raw):
            raise SandboxSecurityError(f"Absolute host/drive path is forbidden: '{virtual_path}'")

        # Split on both '/' and '\' before normalization to catch traversal, colons, and device names.
        raw_parts = re.split(r"[/\\]+", raw)
        self._validate_path_segments(raw_parts, virtual_path)

        posix = raw.replace("\\", "/")
        if not posix.startswith("/"):
            raise SandboxSecurityError(
                f"Virtual path must start with a virtual root (/mnt/workspace, /mnt/uploads, /mnt/outputs): '{virtual_path}'"
            )

        cleaned_parts = [p for p in posix.split("/") if p and p != "."]
        normalized = "/" + "/".join(cleaned_parts)

        if self._match_virtual_root(normalized) is None:
            raise SandboxSecurityError(
                f"Path '{virtual_path}' is outside allowed virtual roots: "
                f"{', '.join(VIRTUAL_ROOT_TO_SUBDIR.keys())}"
            )
        return normalized

    @staticmethod
    def _match_virtual_root(normalized_path: str) -> tuple[str, str] | None:
        """Return (virtual_root, relative_posix_subpath) if normalized_path is under an allowed root."""
        for vroot in VIRTUAL_ROOT_TO_SUBDIR:
            if normalized_path == vroot:
                return vroot, ""
            prefix = f"{vroot}/"
            if normalized_path.startswith(prefix):
                return vroot, normalized_path[len(prefix) :]
        return None

    def _assert_no_symlink_escape(
        self,
        root_host: Path,
        candidate: Path,
        *,
        follow_final_symlink: bool = True,
    ) -> Path:
        """Ensure neither candidate nor any intermediate symlink escapes root_host."""
        rel_parts = candidate.relative_to(root_host).parts
        if not rel_parts:
            return root_host

        parent_parts = rel_parts if follow_final_symlink else rel_parts[:-1]
        current = root_host
        for part in parent_parts:
            current = current / part
            if current.is_symlink() or current.exists():
                resolved_step = current.resolve(strict=False)
                if not resolved_step.is_relative_to(root_host):
                    raise SandboxSecurityError(
                        f"Symlink escape detected while resolving '{candidate}'"
                    )

        if not follow_final_symlink:
            resolved_parent = current.resolve(strict=False)
            if not resolved_parent.is_relative_to(root_host):
                raise SandboxSecurityError(
                    f"Resolved parent '{resolved_parent}' escaped sandbox root '{root_host}'"
                )
            return resolved_parent / rel_parts[-1]

        resolved_final = candidate.resolve(strict=False)
        if not resolved_final.is_relative_to(root_host):
            raise SandboxSecurityError(
                f"Resolved path '{resolved_final}' escaped sandbox root '{root_host}'"
            )
        return resolved_final

    def to_host_path(
        self,
        thread_id: str,
        virtual_path: str,
        *,
        ensure_dirs: bool = True,
        follow_final_symlink: bool = True,
    ) -> Path:
        """Convert a virtual path to its validated host Path."""
        normalized = self.normalize_virtual_path(virtual_path)
        matched = self._match_virtual_root(normalized)
        if matched is None:
            raise SandboxSecurityError(
                f"Path '{virtual_path}' is outside allowed virtual roots"
            )
        vroot, rel_subpath = matched

        if ensure_dirs:
            dirs = self.ensure_thread_dirs(thread_id)
            root_host = dirs[vroot]
        else:
            t_root = self.thread_root(thread_id)
            root_host = (t_root / VIRTUAL_ROOT_TO_SUBDIR[vroot]).resolve(strict=False)

        if not rel_subpath:
            return root_host

        candidate = root_host / Path(*rel_subpath.split("/"))
        return self._assert_no_symlink_escape(
            root_host,
            candidate,
            follow_final_symlink=follow_final_symlink,
        )

    def to_virtual_path(self, thread_id: str, host_path: str | Path) -> str:
        """Convert a host path inside a thread's sandbox roots back to a canonical virtual path."""
        t_root = self.thread_root(thread_id)
        resolved = Path(host_path).resolve(strict=False)
        for vroot, subdir in VIRTUAL_ROOT_TO_SUBDIR.items():
            root_host = (t_root / subdir).resolve(strict=False)
            if resolved.is_relative_to(root_host):
                rel = resolved.relative_to(root_host).as_posix()
                return vroot if rel == "." else f"{vroot}/{rel}"
        raise SandboxSecurityError(
            f"Host path '{host_path}' is outside thread '{thread_id}' virtual roots"
        )

    def is_virtual_root(self, virtual_path: str) -> bool:
        """Return True if virtual_path resolves to one of the top-level virtual roots."""
        normalized = self.normalize_virtual_path(virtual_path)
        return normalized in VIRTUAL_ROOT_TO_SUBDIR


class SandboxProvider(ABC):
    """Abstract base class for isolated thread-scoped execution and file sandboxes."""

    mapper: VirtualPathMapper

    @abstractmethod
    def execute_command(
        self,
        thread_id: str,
        command: str,
        timeout: float | None = None,
        cwd: str = VIRTUAL_WORKSPACE,
    ) -> CommandResult:
        """Execute a shell command inside the thread's sandbox."""

    @abstractmethod
    def read_file(
        self,
        thread_id: str,
        virtual_path: str,
        max_chars: int = 32000,
    ) -> str:
        """Read UTF-8 text content from a file in the sandbox."""

    @abstractmethod
    def write_file(
        self,
        thread_id: str,
        virtual_path: str,
        content: str,
    ) -> str:
        """Write UTF-8 text content to a file in the sandbox and return its virtual path."""

    @abstractmethod
    def write_bytes(
        self,
        thread_id: str,
        virtual_path: str,
        data: bytes,
    ) -> str:
        """Write raw bytes to a file in the sandbox and return its virtual path."""

    @abstractmethod
    def read_bytes(
        self,
        thread_id: str,
        virtual_path: str,
    ) -> bytes:
        """Read raw bytes from a file in the sandbox."""

    @abstractmethod
    def list_dir(
        self,
        thread_id: str,
        virtual_path: str = VIRTUAL_WORKSPACE,
    ) -> list[FileEntry]:
        """List directory entries inside a sandbox virtual directory."""

    @abstractmethod
    def delete_file(
        self,
        thread_id: str,
        virtual_path: str,
    ) -> bool:
        """Delete a file (or non-root directory) in the sandbox. Returns True if deleted."""

    @abstractmethod
    def cleanup_thread(self, thread_id: str) -> None:
        """Clean up sandbox resources and files associated with a thread."""

    @abstractmethod
    def close(self) -> None:
        """Release all global sandbox resources (threads, containers, clients)."""


class HostFilesystemSandboxMixin:
    """Reusable host-filesystem operations backed by VirtualPathMapper.

    Used by both LocalSandbox and DockerSandbox (which bind-mounts thread directories).
    """

    mapper: VirtualPathMapper

    def read_file(
        self,
        thread_id: str,
        virtual_path: str,
        max_chars: int = 32000,
    ) -> str:
        host_path = self.mapper.to_host_path(thread_id, virtual_path, ensure_dirs=False)
        if not host_path.exists():
            raise FileNotFoundError(f"Sandbox file not found: {virtual_path}")
        if host_path.is_dir():
            raise IsADirectoryError(f"Path is a directory, not a file: {virtual_path}")
        with host_path.open("r", encoding="utf-8", errors="replace") as fh:
            if max_chars > 0:
                chunk = fh.read(max_chars + 1)
                if len(chunk) > max_chars:
                    return chunk[:max_chars] + f"\n... [truncated at {max_chars} chars]"
                return chunk
            return fh.read()

    def write_file(
        self,
        thread_id: str,
        virtual_path: str,
        content: str,
    ) -> str:
        normalized = self.mapper.normalize_virtual_path(virtual_path)
        if self.mapper.is_virtual_root(normalized):
            raise SandboxSecurityError(f"Cannot overwrite virtual root directory: {normalized}")
        host_path = self.mapper.to_host_path(thread_id, normalized)
        host_path.parent.mkdir(parents=True, exist_ok=True)
        # Re-validate after parent mkdir to defend against symlink races.
        validated_path = self.mapper.to_host_path(thread_id, normalized)
        validated_path.write_text(content, encoding="utf-8")
        return normalized

    def write_bytes(
        self,
        thread_id: str,
        virtual_path: str,
        data: bytes,
    ) -> str:
        normalized = self.mapper.normalize_virtual_path(virtual_path)
        if self.mapper.is_virtual_root(normalized):
            raise SandboxSecurityError(f"Cannot overwrite virtual root directory: {normalized}")
        host_path = self.mapper.to_host_path(thread_id, normalized)
        host_path.parent.mkdir(parents=True, exist_ok=True)
        validated_path = self.mapper.to_host_path(thread_id, normalized)
        validated_path.write_bytes(data)
        return normalized

    def read_bytes(
        self,
        thread_id: str,
        virtual_path: str,
    ) -> bytes:
        host_path = self.mapper.to_host_path(thread_id, virtual_path, ensure_dirs=False)
        if not host_path.exists():
            raise FileNotFoundError(f"Sandbox file not found: {virtual_path}")
        if host_path.is_dir():
            raise IsADirectoryError(f"Path is a directory, not a file: {virtual_path}")
        return host_path.read_bytes()

    def list_dir(
        self,
        thread_id: str,
        virtual_path: str = VIRTUAL_WORKSPACE,
    ) -> list[FileEntry]:
        listed_vdir = self.mapper.normalize_virtual_path(virtual_path)
        host_dir = self.mapper.to_host_path(thread_id, listed_vdir, ensure_dirs=False)
        if not host_dir.exists():
            if self.mapper.is_virtual_root(listed_vdir):
                return []
            raise FileNotFoundError(f"Sandbox directory not found: {virtual_path}")
        if not host_dir.is_dir():
            raise NotADirectoryError(f"Path is not a directory: {virtual_path}")

        entries: list[FileEntry] = []
        for child in host_dir.iterdir():
            # Skip any symlink pointing outside the sandbox root
            try:
                self.mapper.to_virtual_path(thread_id, child)
                stat = child.stat()
            except (SandboxSecurityError, OSError):
                continue
            modified_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat()
            entries.append(
                FileEntry(
                    name=child.name,
                    virtual_path=f"{listed_vdir}/{child.name}",
                    size=0 if child.is_dir() else stat.st_size,
                    is_dir=child.is_dir(),
                    modified_at=modified_at,
                )
            )
        entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        return entries

    def delete_file(
        self,
        thread_id: str,
        virtual_path: str,
    ) -> bool:
        normalized = self.mapper.normalize_virtual_path(virtual_path)
        if self.mapper.is_virtual_root(normalized):
            raise SandboxSecurityError(f"Cannot delete virtual root directory: {normalized}")

        matched = self.mapper._match_virtual_root(normalized)
        if matched is None:
            raise SandboxSecurityError(f"Path '{virtual_path}' is outside allowed virtual roots")
        vroot, _ = matched
        root_host = self.mapper.ensure_thread_dirs(thread_id)[vroot]

        host_path = self.mapper.to_host_path(
            thread_id,
            normalized,
            follow_final_symlink=False,
        )
        if host_path == root_host:
            raise SandboxSecurityError(f"Cannot delete virtual root directory: {normalized}")

        if not host_path.exists() and not host_path.is_symlink():
            return False

        # Never dereference a symlink target when deleting; unlink the symlink itself.
        if host_path.is_symlink():
            os.unlink(host_path)
            return True

        if host_path.resolve(strict=False) == root_host:
            raise SandboxSecurityError(f"Cannot delete virtual root directory: {normalized}")

        if host_path.is_dir():
            shutil.rmtree(host_path)
        else:
            os.unlink(host_path)
        return True

    def _cleanup_thread_dir(self, thread_id: str) -> None:
        t_root = self.mapper.thread_root(thread_id)
        if t_root.exists():
            shutil.rmtree(t_root, ignore_errors=True)
