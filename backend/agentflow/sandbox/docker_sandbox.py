"""Docker container-pooled sandbox with bind-mounted virtual roots and TTL reaping."""

from __future__ import annotations

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agentflow.sandbox.base import (
    VIRTUAL_OUTPUTS,
    VIRTUAL_UPLOADS,
    VIRTUAL_WORKSPACE,
    CommandResult,
    HostFilesystemSandboxMixin,
    SandboxProvider,
    VirtualPathMapper,
)

logger = logging.getLogger(__name__)


def _decode_bytes(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)


def _truncate_output(text: str, max_chars: int) -> tuple[str, bool]:
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars] + f"\n... [truncated at {max_chars} chars]", True
    return text, False


@dataclass
class _ContainerEntry:
    """Pooled container record tracked per conversation thread."""

    thread_id: str
    container: Any
    last_used: float = field(default_factory=time.monotonic)
    lock: threading.Lock = field(default_factory=threading.Lock)
    disposed: bool = False


class DockerSandbox(HostFilesystemSandboxMixin, SandboxProvider):
    """Session-pooled Docker sandbox with strict virtual bind mounts and idle TTL reaping.

    The `docker` SDK is lazily imported on first container operation so AgentFlow can run
    without Docker installed when configured in `local` mode.
    """

    def __init__(
        self,
        workspace_root: str | Path,
        image: str = "agentflow-sandbox:latest",
        memory_limit: str = "512m",
        cpu_quota: int = 100000,
        network_disabled: bool = True,
        idle_ttl_seconds: int = 600,
        command_timeout_seconds: float = 60.0,
        max_output_chars: int = 16000,
        *,
        client: Any | None = None,
        reaper_interval_seconds: float | None = None,
    ) -> None:
        self.mapper = VirtualPathMapper(workspace_root)
        self.image = image
        self.memory_limit = memory_limit
        self.cpu_quota = cpu_quota
        self.network_disabled = network_disabled
        self.idle_ttl_seconds = idle_ttl_seconds
        self.command_timeout_seconds = command_timeout_seconds
        self.max_output_chars = max_output_chars

        self._client: Any | None = client
        self._pool_lock = threading.RLock()
        self._containers: dict[str, _ContainerEntry] = {}
        self._closed = False
        self._stop_event = threading.Event()
        self._reaper_thread: threading.Thread | None = None

        if idle_ttl_seconds > 0:
            interval = (
                reaper_interval_seconds
                if reaper_interval_seconds is not None and reaper_interval_seconds > 0
                else min(30.0, max(1.0, idle_ttl_seconds / 2.0))
            )
            self._reaper_interval = interval
            self._reaper_thread = threading.Thread(
                target=self._reaper_loop,
                name="agentflow-docker-ttl-reaper",
                daemon=True,
            )
            self._reaper_thread.start()
        else:
            self._reaper_interval = 0.0

    def _get_client(self) -> Any:
        """Lazily initialize and return the Docker SDK client."""
        if self._client is not None:
            return self._client
        with self._pool_lock:
            if self._client is None:
                try:
                    import docker  # type: ignore[import-untyped]
                except ImportError as exc:
                    raise RuntimeError(
                        "DockerSandbox requires the optional 'docker' package. "
                        "Install it with: pip install 'agentflow[docker]'"
                    ) from exc
                self._client = docker.from_env()
        return self._client

    def _create_container(self, thread_id: str, dirs: dict[str, Path]) -> Any:
        """Create and start a hardened detached sandbox container for a thread."""
        safe_tid = self.mapper.validate_thread_id(thread_id)
        client = self._get_client()
        volumes = {
            str(dirs[VIRTUAL_WORKSPACE]): {"bind": VIRTUAL_WORKSPACE, "mode": "rw"},
            str(dirs[VIRTUAL_UPLOADS]): {"bind": VIRTUAL_UPLOADS, "mode": "rw"},
            str(dirs[VIRTUAL_OUTPUTS]): {"bind": VIRTUAL_OUTPUTS, "mode": "rw"},
        }
        return client.containers.run(
            self.image,
            command=["sleep", "infinity"],
            detach=True,
            tty=False,
            working_dir=VIRTUAL_WORKSPACE,
            volumes=volumes,
            mem_limit=self.memory_limit,
            memswap_limit=self.memory_limit,
            cpu_quota=self.cpu_quota,
            pids_limit=128,
            cap_drop=["ALL"],
            network_disabled=self.network_disabled,
            labels={
                "agentflow.sandbox": "true",
                "agentflow.thread_id": safe_tid,
            },
            security_opt=["no-new-privileges"],
            environment={
                "AGENTFLOW_WORKSPACE": VIRTUAL_WORKSPACE,
                "AGENTFLOW_UPLOADS": VIRTUAL_UPLOADS,
                "AGENTFLOW_OUTPUTS": VIRTUAL_OUTPUTS,
                "PYTHONIOENCODING": "utf-8",
            },
        )

    @staticmethod
    def _is_container_running(container: Any) -> bool:
        try:
            reload_fn = getattr(container, "reload", None)
            if callable(reload_fn):
                reload_fn()
            status = getattr(container, "status", "running")
            return status in {"running", "created"}
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _dispose_container(container: Any) -> None:
        try:
            stop_fn = getattr(container, "stop", None)
            if callable(stop_fn):
                stop_fn(timeout=2)
        except Exception:
            logger.debug("Failed stopping sandbox container", exc_info=True)
        try:
            remove_fn = getattr(container, "remove", None)
            if callable(remove_fn):
                remove_fn(force=True)
        except Exception:
            logger.debug("Failed removing sandbox container", exc_info=True)

    def _get_or_create_entry(self, thread_id: str, dirs: dict[str, Path]) -> _ContainerEntry:
        safe_tid = self.mapper.validate_thread_id(thread_id)
        with self._pool_lock:
            if self._closed:
                raise RuntimeError("DockerSandbox has been closed")

            entry = self._containers.get(safe_tid)
            if entry is not None and not entry.disposed:
                if self._is_container_running(entry.container):
                    entry.last_used = time.monotonic()
                    return entry
                entry.disposed = True
                self._dispose_container(entry.container)
                self._containers.pop(safe_tid, None)

            container = self._create_container(safe_tid, dirs)
            entry = _ContainerEntry(
                thread_id=safe_tid,
                container=container,
                last_used=time.monotonic(),
            )
            self._containers[safe_tid] = entry
            return entry

    def _evict_and_dispose_entry(self, entry: _ContainerEntry) -> None:
        """Remove a tainted/expired container entry from pool and forcibly dispose it."""
        with self._pool_lock:
            if self._containers.get(entry.thread_id) is entry:
                self._containers.pop(entry.thread_id, None)
            entry.disposed = True
        self._dispose_container(entry.container)

    def execute_command(
        self,
        thread_id: str,
        command: str,
        timeout: float | None = None,
        cwd: str = VIRTUAL_WORKSPACE,
    ) -> CommandResult:
        dirs = self.mapper.ensure_thread_dirs(thread_id)
        normalized_cwd = self.mapper.normalize_virtual_path(cwd)
        host_cwd = self.mapper.to_host_path(thread_id, normalized_cwd)
        if not host_cwd.exists():
            raise FileNotFoundError(f"Working directory does not exist: {cwd}")
        if not host_cwd.is_dir():
            raise NotADirectoryError(f"Working directory is not a directory: {cwd}")

        if timeout is not None and timeout > 0:
            effective_timeout = min(float(timeout), self.command_timeout_seconds)
        else:
            effective_timeout = self.command_timeout_seconds

        timeout_secs = max(1, math.ceil(effective_timeout))
        exec_argv = [
            "sh",
            "-c",
            'if command -v timeout >/dev/null 2>&1; then timeout -k 5 "$1" sh -c "$2"; else sh -c "$2"; fi',
            "_",
            str(timeout_secs),
            command,
        ]

        # Acquire a live, non-disposed container entry (retry once if raced with reaper/cleanup).
        entry: _ContainerEntry | None = None
        for _attempt in range(2):
            candidate = self._get_or_create_entry(thread_id, dirs)
            candidate.lock.acquire()
            if not candidate.disposed and not self._closed:
                entry = candidate
                break
            candidate.lock.release()

        if entry is None:
            raise RuntimeError(f"Unable to acquire active container for thread '{thread_id}'")

        try:
            entry.last_used = time.monotonic()

            def _run_exec() -> Any:
                return entry.container.exec_run(
                    exec_argv,
                    workdir=normalized_cwd,
                    demux=True,
                    environment={
                        "AGENTFLOW_WORKSPACE": VIRTUAL_WORKSPACE,
                        "AGENTFLOW_UPLOADS": VIRTUAL_UPLOADS,
                        "AGENTFLOW_OUTPUTS": VIRTUAL_OUTPUTS,
                    },
                )

            timed_out = False
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="docker-exec")
            try:
                future = executor.submit(_run_exec)
                try:
                    exec_result = future.result(timeout=effective_timeout)
                except FuturesTimeoutError:
                    timed_out = True
                    # Forcibly terminate & evict the tainted container so runaway processes die.
                    self._evict_and_dispose_entry(entry)
                    return CommandResult(
                        exit_code=-1,
                        stdout="",
                        stderr=f"Command timed out after {effective_timeout}s",
                        timed_out=True,
                        truncated=False,
                    )
                else:
                    entry.last_used = time.monotonic()
            finally:
                executor.shutdown(wait=not timed_out, cancel_futures=timed_out)
        finally:
            entry.lock.release()

        raw_exit = getattr(exec_result, "exit_code", None)
        exit_code = -1 if raw_exit is None else int(raw_exit)
        output = getattr(exec_result, "output", (b"", b""))
        if isinstance(output, tuple) and len(output) == 2:
            raw_stdout, raw_stderr = output
        else:
            raw_stdout, raw_stderr = output, b""

        stdout, out_trunc = _truncate_output(_decode_bytes(raw_stdout), self.max_output_chars)
        stderr, err_trunc = _truncate_output(_decode_bytes(raw_stderr), self.max_output_chars)
        return CommandResult(
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=False,
            truncated=out_trunc or err_trunc,
        )

    def reap_idle_containers(self, *, now: float | None = None) -> list[str]:
        """Stop and remove idle containers without evicting busy containers.

        Returns the list of reaped `thread_id` values.
        """
        if self.idle_ttl_seconds <= 0:
            return []
        current = time.monotonic() if now is None else now

        with self._pool_lock:
            candidates = list(self._containers.values())

        reaped_ids: list[str] = []
        for entry in candidates:
            if current - entry.last_used < self.idle_ttl_seconds:
                continue
            if not entry.lock.acquire(blocking=False):
                # Container is actively executing a command; never evict it.
                continue
            try:
                if entry.disposed:
                    continue
                if current - entry.last_used < self.idle_ttl_seconds:
                    continue
                self._evict_and_dispose_entry(entry)
                reaped_ids.append(entry.thread_id)
            finally:
                entry.lock.release()
        return reaped_ids

    def _reaper_loop(self) -> None:
        while not self._stop_event.wait(self._reaper_interval):
            try:
                self.reap_idle_containers()
            except Exception:
                logger.warning("DockerSandbox TTL reaper encountered an error", exc_info=True)

    def cleanup_thread(self, thread_id: str) -> None:
        safe_tid = self.mapper.validate_thread_id(thread_id)
        with self._pool_lock:
            entry = self._containers.pop(safe_tid, None)
        if entry is not None:
            with entry.lock:
                entry.disposed = True
                self._dispose_container(entry.container)
        self._cleanup_thread_dir(safe_tid)

    def close(self) -> None:
        with self._pool_lock:
            self._closed = True
            self._stop_event.set()
            entries = list(self._containers.values())
            self._containers.clear()
            client = self._client
            self._client = None

        if self._reaper_thread is not None and self._reaper_thread.is_alive():
            self._reaper_thread.join(timeout=2.0)

        for entry in entries:
            with entry.lock:
                entry.disposed = True
                self._dispose_container(entry.container)

        if client is not None:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    logger.debug("Failed closing docker client", exc_info=True)
