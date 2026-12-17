"""Unit tests for VirtualPathMapper, LocalSandbox, DockerSandbox, factory, and sandbox tools."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agentflow.config.settings import AgentFlowSettings, DockerSandboxConfig, SandboxConfig
from agentflow.sandbox import (
    VIRTUAL_OUTPUTS,
    VIRTUAL_UPLOADS,
    VIRTUAL_WORKSPACE,
    DockerSandbox,
    LocalSandbox,
    SandboxSecurityError,
    VirtualPathMapper,
    build_sandbox_tools,
    create_sandbox,
)

# ---------------------------------------------------------------------------
# VirtualPathMapper security & path mapping tests
# ---------------------------------------------------------------------------


def test_mapper_valid_and_invalid_thread_ids(tmp_path: Path) -> None:
    mapper = VirtualPathMapper(tmp_path)

    assert mapper.validate_thread_id("thread_01-abc") == "thread_01-abc"
    assert mapper.validate_thread_id("a" * 64) == "a" * 64

    for bad_tid in [
        "",
        "a" * 65,
        "../escape",
        "thread/nested",
        "thread\\nested",
        "thread with spaces",
        "thread;rm -rf",
        ".hidden",
    ]:
        with pytest.raises(SandboxSecurityError):
            mapper.validate_thread_id(bad_tid)


def test_mapper_virtual_roots_traversal_drive_ads_and_device_names(tmp_path: Path) -> None:
    mapper = VirtualPathMapper(tmp_path)

    ws_file = mapper.to_host_path("t1", "/mnt/workspace/sub/hello.txt")
    up_file = mapper.to_host_path("t1", "/mnt/uploads/input.csv")
    out_file = mapper.to_host_path("t1", "/mnt/outputs/report.md")

    assert ws_file.is_relative_to(tmp_path / "t1" / "workspace")
    assert up_file.is_relative_to(tmp_path / "t1" / "uploads")
    assert out_file.is_relative_to(tmp_path / "t1" / "outputs")
    assert mapper.to_virtual_path("t1", out_file) == "/mnt/outputs/report.md"

    for bad_path in [
        "",
        "relative/path.txt",
        "/etc/passwd",
        "/mnt/workspace_evil/file.txt",
        "/mnt/workspace/../uploads/secret.txt",
        "/mnt/workspace/sub/../../outside.txt",
        "/mnt/workspace\\..\\outside.txt",
        "C:\\Windows\\System32\\cmd.exe",
        "/mnt/workspace/C:/Windows/System32",
        "/mnt/workspace/file.txt:hidden_stream",
        "/mnt/workspace/CON",
        "/mnt/workspace/con.txt",
        "/mnt/workspace/NUL",
        "/mnt/workspace/COM1.log",
        "/mnt/workspace/LPT9",
        "/mnt/workspace/null\x00byte.txt",
    ]:
        with pytest.raises(SandboxSecurityError):
            mapper.to_host_path("t1", bad_path)


def test_mapper_symlink_escape_rejection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sandbox_root = tmp_path / "threads"
    outside_secret = tmp_path / "outside_secret.txt"
    outside_secret.write_text("top-secret", encoding="utf-8")

    mapper = VirtualPathMapper(sandbox_root)
    dirs = mapper.ensure_thread_dirs("t_sym")
    link_path = dirs[VIRTUAL_WORKSPACE] / "escape_link.txt"

    symlink_created = False
    try:
        os.symlink(outside_secret, link_path)
        symlink_created = True
    except OSError:
        symlink_created = False

    if symlink_created:
        with pytest.raises(SandboxSecurityError):
            mapper.to_host_path("t_sym", "/mnt/workspace/escape_link.txt")
    else:
        orig_resolve = Path.resolve

        def _fake_resolve(self: Path, strict: bool = False) -> Path:
            if self.name == "escape_link.txt":
                return outside_secret.resolve()
            return orig_resolve(self, strict=strict)

        monkeypatch.setattr(Path, "resolve", _fake_resolve)
        with pytest.raises(SandboxSecurityError):
            mapper.to_host_path("t_sym", "/mnt/workspace/escape_link.txt")


def test_delete_file_on_self_symlink_does_not_delete_virtual_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sb = LocalSandbox(tmp_path)
    tid = "t_self_sym"
    sb.write_file(tid, "/mnt/workspace/important.txt", "keep-me")
    ws_dir = sb.mapper.to_host_path(tid, VIRTUAL_WORKSPACE)
    self_link = ws_dir / "loop_to_root"

    try:
        os.symlink(ws_dir, self_link, target_is_directory=True)
        symlink_ok = True
    except OSError:
        symlink_ok = False

    if symlink_ok:
        # Deleting the symlink must unlink only the symlink and preserve /mnt/workspace
        assert sb.delete_file(tid, "/mnt/workspace/loop_to_root") is True
        assert not self_link.exists() and not self_link.is_symlink()
        assert sb.read_file(tid, "/mnt/workspace/important.txt") == "keep-me"
    else:
        # Simulate resolving a non-symlink child back to root_host -> must be blocked
        dummy = ws_dir / "fake_root_alias"
        dummy.write_text("x", encoding="utf-8")
        orig_resolve = Path.resolve

        def _fake_resolve(self: Path, strict: bool = False) -> Path:
            if self.name == "fake_root_alias":
                return ws_dir
            return orig_resolve(self, strict=strict)

        monkeypatch.setattr(Path, "resolve", _fake_resolve)
        with pytest.raises(SandboxSecurityError):
            sb.delete_file(tid, "/mnt/workspace/fake_root_alias")
        assert sb.read_file(tid, "/mnt/workspace/important.txt") == "keep-me"


# ---------------------------------------------------------------------------
# LocalSandbox file ops, env sanitization, rewriting, timeout, truncation
# ---------------------------------------------------------------------------


def test_local_sandbox_file_operations_and_cleanup(tmp_path: Path) -> None:
    sb = LocalSandbox(tmp_path)
    tid = "thread_files"

    written = sb.write_file(tid, "/mnt/workspace/notes/a.txt", "hello world")
    assert written == "/mnt/workspace/notes/a.txt"
    assert sb.read_file(tid, "/mnt/workspace/notes/a.txt") == "hello world"
    assert "truncated" in sb.read_file(tid, "/mnt/workspace/notes/a.txt", max_chars=5)

    bin_path = sb.write_bytes(tid, "/mnt/uploads/data.bin", b"\x00\x01\x02abc")
    assert bin_path == "/mnt/uploads/data.bin"
    assert sb.read_bytes(tid, "/mnt/uploads/data.bin") == b"\x00\x01\x02abc"

    entries = sb.list_dir(tid, "/mnt/workspace")
    assert any(e.name == "notes" and e.is_dir and e.virtual_path == "/mnt/workspace/notes" for e in entries)

    assert sb.delete_file(tid, "/mnt/workspace/notes/a.txt") is True
    assert sb.delete_file(tid, "/mnt/workspace/notes/a.txt") is False

    with pytest.raises(SandboxSecurityError):
        sb.delete_file(tid, "/mnt/workspace")
    with pytest.raises(SandboxSecurityError):
        sb.write_file(tid, "/mnt/outputs", "cannot overwrite root")

    sb.cleanup_thread(tid)
    assert not (tmp_path / tid).exists()


def test_local_sandbox_exec_env_sanitization_and_virtual_path_rewrite(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-openai")
    monkeypatch.setenv("MY_APP_SECRET", "top-secret-val")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret_token")
    monkeypatch.setenv("DB_PASSWORD", "hunter2")
    monkeypatch.setenv("PGPASSWORD", "pg-secret")
    monkeypatch.setenv("AGENTFLOW_POSTGRES_DSN", "postgresql://user:pass@host/db")
    monkeypatch.setenv("AGENTFLOW_REDIS_URL", "redis://:pass@host:6379/0")
    monkeypatch.setenv("SESSION_JWT_KEY", "jwt-secret")
    monkeypatch.setenv("AGENTFLOW_SAFE_TEST_VAR", "visible_value")

    sb = LocalSandbox(tmp_path, command_timeout_seconds=10.0, max_output_chars=400)
    tid = "thread_exec"
    sb.write_file(tid, "/mnt/uploads/sample.txt", "payload-42")

    py = f'"{sys.executable}"'
    code = (
        "import os, pathlib; "
        "data = pathlib.Path('/mnt/uploads/sample.txt').read_text(encoding='utf-8'); "
        "pathlib.Path('/mnt/outputs/out.txt').write_text(data + '-done', encoding='utf-8'); "
        "sensitive = ('OPENAI_API_KEY','MY_APP_SECRET','GITHUB_TOKEN','DB_PASSWORD',"
        "'PGPASSWORD','AGENTFLOW_POSTGRES_DSN','AGENTFLOW_REDIS_URL','SESSION_JWT_KEY'); "
        "leaked = [k for k in sensitive if k in os.environ]; "
        "print('LEAKED=' + ','.join(leaked)); "
        "print('SAFE=' + os.environ.get('AGENTFLOW_SAFE_TEST_VAR', '')); "
        "print('HAS_WS=' + str(bool(os.environ.get('AGENTFLOW_WORKSPACE')))); "
        "print('HAS_UP=' + str(bool(os.environ.get('AGENTFLOW_UPLOADS')))); "
        "print('HAS_OUT=' + str(bool(os.environ.get('AGENTFLOW_OUTPUTS'))))"
    )
    res = sb.execute_command(tid, f'{py} -c "{code}"')

    assert res.exit_code == 0, res.stderr
    assert res.timed_out is False
    assert "LEAKED=\n" in res.stdout or res.stdout.startswith("LEAKED=\n")
    assert "SAFE=visible_value" in res.stdout
    assert "HAS_WS=True" in res.stdout
    assert "HAS_UP=True" in res.stdout
    assert "HAS_OUT=True" in res.stdout
    assert sb.read_file(tid, "/mnt/outputs/out.txt") == "payload-42-done"


def test_local_sandbox_timeout_clamping_and_output_truncation(tmp_path: Path) -> None:
    sb = LocalSandbox(tmp_path, command_timeout_seconds=0.4, max_output_chars=50)
    py = f'"{sys.executable}"'

    # Output truncation
    trunc_res = sb.execute_command("t_trunc", f'{py} -c "print(\'A\' * 200)"')
    assert trunc_res.exit_code == 0
    assert trunc_res.truncated is True
    assert "truncated at 50 chars" in trunc_res.stdout

    # Timeout clamping: caller requests 999s, clamped to sandbox's 0.4s max
    started = time.monotonic()
    timeout_res = sb.execute_command(
        "t_timeout",
        f'{py} -c "import time; time.sleep(10)"',
        timeout=999.0,
    )
    elapsed = time.monotonic() - started
    assert timeout_res.timed_out is True
    assert timeout_res.exit_code == -1
    assert "timed out after 0.4s" in timeout_res.stderr.lower()
    assert elapsed < 5.0


# ---------------------------------------------------------------------------
# DockerSandbox mocked container pool, hardening, timeout eviction, busy reaper
# ---------------------------------------------------------------------------


def _make_fake_docker_client(
    exec_delay: float = 0.0,
    exit_code: int | None = 0,
    block_event: threading.Event | None = None,
    entered_event: threading.Event | None = None,
) -> tuple[MagicMock, list[MagicMock]]:
    created_containers: list[MagicMock] = []
    client = MagicMock()

    def _run(image: str, **kwargs: object) -> MagicMock:
        container = MagicMock()
        container.status = "running"
        container.run_kwargs = {"image": image, **kwargs}

        def _exec_run(cmd: list[str], **exec_kwargs: object) -> SimpleNamespace:
            if entered_event is not None:
                entered_event.set()
            if block_event is not None:
                block_event.wait(timeout=5.0)
            if exec_delay > 0:
                time.sleep(exec_delay)
            return SimpleNamespace(
                exit_code=exit_code,
                output=(f"ran:{cmd[-1]}@{exec_kwargs.get('workdir')}".encode(), b""),
            )

        container.exec_run.side_effect = _exec_run
        created_containers.append(container)
        return container

    client.containers.run.side_effect = _run
    return client, created_containers


def test_docker_sandbox_container_pool_hardening_and_reaper(tmp_path: Path) -> None:
    client, containers = _make_fake_docker_client()
    sb = DockerSandbox(
        workspace_root=tmp_path,
        image="agentflow-sandbox:test",
        memory_limit="256m",
        cpu_quota=50000,
        network_disabled=True,
        idle_ttl_seconds=10,
        command_timeout_seconds=5.0,
        max_output_chars=100,
        client=client,
        reaper_interval_seconds=60.0,
    )
    try:
        r1 = sb.execute_command("dock_1", "echo hello", cwd="/mnt/workspace")
        r2 = sb.execute_command("dock_1", "echo again", cwd="/mnt/outputs")
        assert r1.exit_code == 0
        assert "ran:echo hello@/mnt/workspace" in r1.stdout
        assert "ran:echo again@/mnt/outputs" in r2.stdout

        assert len(containers) == 1
        run_kwargs = containers[0].run_kwargs
        assert run_kwargs["image"] == "agentflow-sandbox:test"
        assert run_kwargs["mem_limit"] == "256m"
        assert run_kwargs["memswap_limit"] == "256m"
        assert run_kwargs["cpu_quota"] == 50000
        assert run_kwargs["pids_limit"] == 128
        assert run_kwargs["cap_drop"] == ["ALL"]
        assert run_kwargs["network_disabled"] is True
        volumes = run_kwargs["volumes"]
        bound_targets = {spec["bind"] for spec in volumes.values()}
        assert bound_targets == {VIRTUAL_WORKSPACE, VIRTUAL_UPLOADS, VIRTUAL_OUTPUTS}

        reaped_early = sb.reap_idle_containers(now=time.monotonic() + 1.0)
        assert reaped_early == []

        reaped_late = sb.reap_idle_containers(now=time.monotonic() + 20.0)
        assert reaped_late == ["dock_1"]
        containers[0].stop.assert_called()
        containers[0].remove.assert_called_with(force=True)
    finally:
        sb.close()


def test_docker_sandbox_reaper_skips_busy_container(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()
    client, containers = _make_fake_docker_client(block_event=release, entered_event=entered)
    sb = DockerSandbox(
        workspace_root=tmp_path,
        idle_ttl_seconds=5,
        command_timeout_seconds=5.0,
        client=client,
        reaper_interval_seconds=60.0,
    )
    results: list[object] = []

    def _worker() -> None:
        results.append(sb.execute_command("dock_busy", "long_task"))

    try:
        t = threading.Thread(target=_worker)
        t.start()
        assert entered.wait(timeout=3.0)

        # Even if clock is far in the future, reaper must NOT evict an actively executing container
        reaped = sb.reap_idle_containers(now=time.monotonic() + 1000.0)
        assert reaped == []
        containers[0].remove.assert_not_called()

        release.set()
        t.join(timeout=3.0)
        assert len(results) == 1
        assert results[0].exit_code == 0  # type: ignore[union-attr]

        # Once finished and idle, reaper can safely evict
        reaped_after = sb.reap_idle_containers(now=time.monotonic() + 1000.0)
        assert reaped_after == ["dock_busy"]
    finally:
        release.set()
        sb.close()


def test_docker_sandbox_timeout_clamping_eviction_and_none_exit_code(tmp_path: Path) -> None:
    # 1. Timeout clamps to command_timeout_seconds and evicts tainted container
    client, containers = _make_fake_docker_client(exec_delay=0.6)
    sb = DockerSandbox(
        workspace_root=tmp_path,
        idle_ttl_seconds=0,
        command_timeout_seconds=0.15,
        client=client,
    )
    try:
        res = sb.execute_command("dock_to", "sleep 5", timeout=999.0)
        assert res.timed_out is True
        assert res.exit_code == -1
        assert "0.15s" in res.stderr
        assert len(containers) == 1
        containers[0].remove.assert_called_with(force=True)
        assert "dock_to" not in sb._containers
    finally:
        sb.close()

    # 2. None exit_code maps to -1 (never silent 0)
    client_none, _ = _make_fake_docker_client(exit_code=None)
    sb_none = DockerSandbox(
        workspace_root=tmp_path,
        idle_ttl_seconds=0,
        client=client_none,
    )
    try:
        res_none = sb_none.execute_command("dock_none", "echo weird")
        assert res_none.exit_code == -1
    finally:
        sb_none.close()


# ---------------------------------------------------------------------------
# Factory & LangChain tool bindings
# ---------------------------------------------------------------------------


def test_create_sandbox_factory(tmp_path: Path) -> None:
    local_settings = AgentFlowSettings(
        sandbox=SandboxConfig(mode="local", workspace_root=str(tmp_path / "local"))
    )
    local_sb = create_sandbox(local_settings)
    assert isinstance(local_sb, LocalSandbox)
    local_sb.close()

    docker_settings = AgentFlowSettings(
        sandbox=SandboxConfig(
            mode="docker",
            workspace_root=str(tmp_path / "docker"),
            docker=DockerSandboxConfig(idle_ttl_seconds=0),
        )
    )
    docker_sb = create_sandbox(docker_settings)
    assert isinstance(docker_sb, DockerSandbox)
    docker_sb.close()


def test_build_sandbox_tools_and_artifact_callbacks(tmp_path: Path) -> None:
    sb = LocalSandbox(tmp_path)
    created_artifacts: list[str] = []
    tools = {
        t.name: t
        for t in build_sandbox_tools(
            sb,
            thread_id="tool_thread",
            on_artifact_created=created_artifacts.append,
        )
    }

    assert set(tools.keys()) == {
        "execute_command",
        "read_file",
        "write_file",
        "list_dir",
        "delete_file",
    }

    # Writing to /mnt/workspace should NOT emit artifact callback
    ws_msg = tools["write_file"].invoke({"path": "/mnt/workspace/draft.txt", "content": "draft"})
    assert "Successfully wrote" in ws_msg
    assert created_artifacts == []

    # Writing to /mnt/outputs MUST emit artifact callback
    out_msg = tools["write_file"].invoke(
        {"path": "/mnt/outputs/final_report.md", "content": "# Final Report"}
    )
    assert "Successfully wrote" in out_msg
    assert created_artifacts == ["/mnt/outputs/final_report.md"]

    # Script-generated file under /mnt/outputs via execute_command also triggers callback
    py = f'"{sys.executable}"'
    cmd_res = json.loads(
        tools["execute_command"].invoke(
            {
                "command": (
                    f'{py} -c "import pathlib; '
                    "pathlib.Path('/mnt/outputs/script_out.csv').write_text('a,b\\n1,2\\n', encoding='utf-8')\""
                )
            }
        )
    )
    assert cmd_res["exit_code"] == 0
    assert "/mnt/outputs/script_out.csv" in created_artifacts

    assert tools["read_file"].invoke({"path": "/mnt/outputs/final_report.md"}) == "# Final Report"

    listed = json.loads(tools["list_dir"].invoke({"path": "/mnt/outputs"}))
    assert any(item["name"] == "final_report.md" for item in listed)

    del_msg = tools["delete_file"].invoke({"path": "/mnt/workspace/draft.txt"})
    assert "Deleted" in del_msg

    # Security violation returns clean error message instead of crashing agent loop
    err_msg = tools["read_file"].invoke({"path": "/mnt/workspace/../../etc/passwd"})
    assert err_msg.startswith("Error:")
