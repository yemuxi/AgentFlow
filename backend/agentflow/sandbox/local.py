"""Cross-platform local process sandbox backed by VirtualPathMapper."""

from __future__ import annotations

import os
import re
import signal
import subprocess
from pathlib import Path

from agentflow.sandbox.base import (
    VIRTUAL_OUTPUTS,
    VIRTUAL_UPLOADS,
    VIRTUAL_WORKSPACE,
    CommandResult,
    HostFilesystemSandboxMixin,
    SandboxProvider,
    VirtualPathMapper,
)

_SENSITIVE_ENV_RE = re.compile(
    r".*(API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PWD|PRIVATE_KEY|ACCESS_KEY|"
    r"CREDENTIAL|DATABASE_URL|POSTGRES_DSN|REDIS_URL|DSN|COOKIE|JWT).*",
    re.IGNORECASE,
)

_VIRTUAL_PATH_TOKEN_RE = re.compile(
    r"(?P<root>/mnt/(?:workspace|uploads|outputs))(?P<rest>(?:/[^\s\"':;,)}\]]*)?)(?=$|[\s\"':;,)}\]])"
)


def _is_sensitive_env_key(key: str) -> bool:
    return bool(_SENSITIVE_ENV_RE.match(key))


def _coerce_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _truncate_output(text: str, max_chars: int) -> tuple[str, bool]:
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars] + f"\n... [truncated at {max_chars} chars]", True
    return text, False


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Forcibly terminate a subprocess and all of its descendant processes."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                check=False,
                timeout=5.0,
            )
        except OSError:
            pass
        if proc.poll() is None:
            proc.kill()
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            proc.kill()


class LocalSandbox(HostFilesystemSandboxMixin, SandboxProvider):
    """Local subprocess sandbox with virtual path isolation and environment sanitization."""

    def __init__(
        self,
        workspace_root: str | Path,
        command_timeout_seconds: float = 60.0,
        max_output_chars: int = 16000,
    ) -> None:
        self.mapper = VirtualPathMapper(workspace_root)
        self.command_timeout_seconds = command_timeout_seconds
        self.max_output_chars = max_output_chars

    def _build_sanitized_env(self, dirs: dict[str, Path]) -> dict[str, str]:
        """Build a child process environment stripped of sensitive secrets/credentials/DSNs."""
        env = {k: v for k, v in os.environ.items() if not _is_sensitive_env_key(k)}
        env["AGENTFLOW_WORKSPACE"] = str(dirs[VIRTUAL_WORKSPACE])
        env["AGENTFLOW_UPLOADS"] = str(dirs[VIRTUAL_UPLOADS])
        env["AGENTFLOW_OUTPUTS"] = str(dirs[VIRTUAL_OUTPUTS])
        env.setdefault("PYTHONIOENCODING", "utf-8")
        return env

    @staticmethod
    def _rewrite_virtual_paths(command: str, dirs: dict[str, Path]) -> str:
        """Rewrite /mnt/{workspace,uploads,outputs} references in a shell command to host paths."""

        def _replace(match: re.Match[str]) -> str:
            vroot = match.group("root")
            rest = match.group("rest") or ""
            replaced = dirs[vroot].as_posix() + rest
            start_idx = match.start()
            prev_char = command[start_idx - 1] if start_idx > 0 else ""
            already_quoted = prev_char in {"'", '"'}
            if not already_quoted and any(ch.isspace() for ch in replaced):
                return f'"{replaced}"'
            return replaced

        return _VIRTUAL_PATH_TOKEN_RE.sub(_replace, command)

    def execute_command(
        self,
        thread_id: str,
        command: str,
        timeout: float | None = None,
        cwd: str = VIRTUAL_WORKSPACE,
    ) -> CommandResult:
        dirs = self.mapper.ensure_thread_dirs(thread_id)
        host_cwd = self.mapper.to_host_path(thread_id, cwd)
        if not host_cwd.exists():
            raise FileNotFoundError(f"Working directory does not exist: {cwd}")
        if not host_cwd.is_dir():
            raise NotADirectoryError(f"Working directory is not a directory: {cwd}")

        if timeout is not None and timeout > 0:
            effective_timeout = min(float(timeout), self.command_timeout_seconds)
        else:
            effective_timeout = self.command_timeout_seconds

        env = self._build_sanitized_env(dirs)
        rewritten_cmd = self._rewrite_virtual_paths(command, dirs)

        popen_kwargs: dict[str, object] = {
            "shell": True,
            "cwd": str(host_cwd),
            "env": env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(rewritten_cmd, **popen_kwargs)  # type: ignore[arg-type]
        try:
            raw_stdout, raw_stderr = proc.communicate(timeout=effective_timeout)
            stdout, out_trunc = _truncate_output(raw_stdout or "", self.max_output_chars)
            stderr, err_trunc = _truncate_output(raw_stderr or "", self.max_output_chars)
            return CommandResult(
                exit_code=proc.returncode if proc.returncode is not None else -1,
                stdout=stdout,
                stderr=stderr,
                timed_out=False,
                truncated=out_trunc or err_trunc,
            )
        except subprocess.TimeoutExpired as exc:
            _kill_process_tree(proc)
            try:
                post_out, post_err = proc.communicate(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                post_out, post_err = "", ""

            combined_raw_out = _coerce_text(exc.stdout) or _coerce_text(post_out)
            combined_raw_err = _coerce_text(exc.stderr) or _coerce_text(post_err)
            stdout, out_trunc = _truncate_output(combined_raw_out, self.max_output_chars)
            timeout_note = f"Command timed out after {effective_timeout}s"
            combined_stderr = (
                f"{combined_raw_err}\n{timeout_note}".strip()
                if combined_raw_err
                else timeout_note
            )
            stderr, err_trunc = _truncate_output(combined_stderr, self.max_output_chars)
            return CommandResult(
                exit_code=-1,
                stdout=stdout,
                stderr=stderr,
                timed_out=True,
                truncated=out_trunc or err_trunc,
            )

    def cleanup_thread(self, thread_id: str) -> None:
        self._cleanup_thread_dir(thread_id)

    def close(self) -> None:
        """No persistent background resources to release for LocalSandbox."""
        return
