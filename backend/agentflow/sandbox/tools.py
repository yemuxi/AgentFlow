"""LangChain tool bindings exposing thread-scoped SandboxProvider operations."""

from __future__ import annotations

import json
from collections.abc import Callable

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from agentflow.sandbox.base import (
    VIRTUAL_OUTPUTS,
    VIRTUAL_WORKSPACE,
    SandboxProvider,
    SandboxSecurityError,
)


class _ExecuteCommandInput(BaseModel):
    command: str = Field(
        description=(
            "Shell command to execute inside the sandbox. Virtual paths "
            "/mnt/workspace, /mnt/uploads, and /mnt/outputs are available."
        )
    )
    cwd: str = Field(
        default=VIRTUAL_WORKSPACE,
        description="Working directory virtual path (defaults to /mnt/workspace).",
    )
    timeout: float | None = Field(
        default=None,
        gt=0,
        le=300,
        description="Optional timeout in seconds (clamped to the sandbox maximum).",
    )


class _ReadFileInput(BaseModel):
    path: str = Field(
        description="Virtual file path under /mnt/workspace, /mnt/uploads, or /mnt/outputs."
    )
    max_chars: int = Field(
        default=32000,
        ge=1,
        description="Maximum number of characters to return.",
    )


class _WriteFileInput(BaseModel):
    path: str = Field(
        description=(
            "Destination virtual file path under /mnt/workspace, /mnt/uploads, or /mnt/outputs. "
            "Write user-facing deliverable artifacts under /mnt/outputs/."
        )
    )
    content: str = Field(description="UTF-8 text content to write to the file.")


class _ListDirInput(BaseModel):
    path: str = Field(
        default=VIRTUAL_WORKSPACE,
        description="Virtual directory path to list (defaults to /mnt/workspace).",
    )


class _DeleteFileInput(BaseModel):
    path: str = Field(
        description="Virtual path of the file or non-root directory to delete."
    )


def _snapshot_outputs(sandbox: SandboxProvider, thread_id: str) -> dict[str, tuple[int, int]]:
    """Snapshot relative virtual paths -> (mtime_ns, size) for files under /mnt/outputs."""
    snapshot: dict[str, tuple[int, int]] = {}
    try:
        outputs_host = sandbox.mapper.to_host_path(thread_id, VIRTUAL_OUTPUTS)
        if not outputs_host.exists() or not outputs_host.is_dir():
            return snapshot
        for path in outputs_host.rglob("*"):
            if path.is_dir():
                continue
            try:
                vpath = sandbox.mapper.to_virtual_path(thread_id, path)
                if not vpath.startswith(f"{VIRTUAL_OUTPUTS}/"):
                    continue
                stat = path.stat()
            except (SandboxSecurityError, OSError):
                continue
            snapshot[vpath] = (stat.st_mtime_ns, stat.st_size)
    except (SandboxSecurityError, OSError):
        return snapshot
    return snapshot


def build_sandbox_tools(
    sandbox: SandboxProvider,
    thread_id: str,
    on_artifact_created: Callable[[str], None] | None = None,
) -> list[BaseTool]:
    """Build thread-bound LangChain tools for command execution and virtual file operations."""

    def _execute_command(
        command: str,
        cwd: str = VIRTUAL_WORKSPACE,
        timeout: float | None = None,
    ) -> str:
        before = _snapshot_outputs(sandbox, thread_id) if on_artifact_created is not None else {}
        try:
            result = sandbox.execute_command(
                thread_id=thread_id,
                command=command,
                timeout=timeout,
                cwd=cwd,
            )
        except (
            SandboxSecurityError,
            FileNotFoundError,
            NotADirectoryError,
            ValueError,
            OSError,
            RuntimeError,
        ) as exc:
            return f"Error: {exc}"

        if on_artifact_created is not None:
            after = _snapshot_outputs(sandbox, thread_id)
            for vpath, meta in sorted(after.items()):
                if before.get(vpath) != meta:
                    on_artifact_created(vpath)

        return json.dumps(result.model_dump(), ensure_ascii=False)

    def _read_file(path: str, max_chars: int = 32000) -> str:
        try:
            return sandbox.read_file(thread_id=thread_id, virtual_path=path, max_chars=max_chars)
        except (SandboxSecurityError, FileNotFoundError, IsADirectoryError, OSError) as exc:
            return f"Error: {exc}"

    def _write_file(path: str, content: str) -> str:
        try:
            written_path = sandbox.write_file(
                thread_id=thread_id,
                virtual_path=path,
                content=content,
            )
            if (
                on_artifact_created is not None
                and written_path.startswith(f"{VIRTUAL_OUTPUTS}/")
            ):
                on_artifact_created(written_path)
            return f"Successfully wrote {len(content)} characters to {written_path}"
        except (SandboxSecurityError, OSError, ValueError) as exc:
            return f"Error: {exc}"

    def _list_dir(path: str = VIRTUAL_WORKSPACE) -> str:
        try:
            entries = sandbox.list_dir(thread_id=thread_id, virtual_path=path)
            return json.dumps([e.model_dump() for e in entries], ensure_ascii=False)
        except (SandboxSecurityError, FileNotFoundError, NotADirectoryError, OSError) as exc:
            return f"Error: {exc}"

    def _delete_file(path: str) -> str:
        try:
            deleted = sandbox.delete_file(thread_id=thread_id, virtual_path=path)
            if deleted:
                return f"Deleted {path}"
            return f"Path not found (nothing deleted): {path}"
        except (SandboxSecurityError, OSError) as exc:
            return f"Error: {exc}"

    return [
        StructuredTool.from_function(
            func=_execute_command,
            name="execute_command",
            description=(
                "Execute a shell command inside the isolated thread sandbox. "
                "Returns JSON with exit_code, stdout, stderr, timed_out, and truncated."
            ),
            args_schema=_ExecuteCommandInput,
        ),
        StructuredTool.from_function(
            func=_read_file,
            name="read_file",
            description="Read UTF-8 text from a file in /mnt/workspace, /mnt/uploads, or /mnt/outputs.",
            args_schema=_ReadFileInput,
        ),
        StructuredTool.from_function(
            func=_write_file,
            name="write_file",
            description=(
                "Write UTF-8 text to a file in /mnt/workspace or /mnt/outputs. "
                "Files written under /mnt/outputs/ are registered as user-downloadable artifacts."
            ),
            args_schema=_WriteFileInput,
        ),
        StructuredTool.from_function(
            func=_list_dir,
            name="list_dir",
            description="List files and subdirectories in a sandbox virtual directory.",
            args_schema=_ListDirInput,
        ),
        StructuredTool.from_function(
            func=_delete_file,
            name="delete_file",
            description="Delete a file or non-root directory inside the sandbox.",
            args_schema=_DeleteFileInput,
        ),
    ]
