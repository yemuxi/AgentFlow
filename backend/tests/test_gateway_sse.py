"""End-to-end integration tests for the AgentFlow FastAPI Gateway and SSE streaming plane."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sse_starlette.sse import AppStatus

from agentflow.config.settings import (
    BACKEND_ROOT,
    AgentFlowSettings,
    MCPConfig,
    ModelsConfig,
    PersistenceConfig,
    RedisConfig,
    SandboxConfig,
    SkillsConfig,
)
from agentflow.engine.runner import EngineRuntime
from agentflow.gateway.app import create_app


@pytest.fixture(autouse=True)
def _reset_sse_starlette_event() -> None:
    """Prevent sse-starlette AppStatus event loop leaks across pytest-asyncio test loops."""
    AppStatus.should_exit_event = None
    AppStatus.should_exit = False


@pytest_asyncio.fixture
async def gateway_client(
    tmp_path: Path,
) -> AsyncIterator[tuple[httpx.AsyncClient, EngineRuntime, FastAPI]]:
    """Spin up an isolated EngineRuntime (MockDemoChatModel + temp SQLite + temp sandbox) & Gateway."""
    settings = AgentFlowSettings(
        mode="embedded",
        models=ModelsConfig(default_profile="mock"),
        sandbox=SandboxConfig(
            mode="local",
            workspace_root=str(tmp_path / "threads"),
        ),
        persistence=PersistenceConfig(
            checkpointer_backend="sqlite",
            sqlite_path=str(tmp_path / "agentflow_test.db"),
            memory_debounce_seconds=0.1,
        ),
        redis=RedisConfig(enabled=False),
        mcp=MCPConfig(config_path=str(tmp_path / "empty_mcp.json")),
        skills=SkillsConfig(directories=[str(BACKEND_ROOT / "skills")]),
    )
    runtime = EngineRuntime(settings)
    await runtime.start(start_worker=True)
    app = create_app(settings=settings, runtime=runtime)
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            timeout=httpx.Timeout(30.0),
        ) as client:
            yield client, runtime, app
    finally:
        await runtime.stop()


async def _stream_sse_until(
    app: FastAPI,
    thread_id: str,
    *,
    stop_types: set[str],
    trigger: Callable[[], Awaitable[Any]],
    replay: bool = True,
    timeout: float = 20.0,
) -> list[dict[str, Any]]:
    """Stream real ASGI SSE frames from EventSourceResponse until a stop event arrives."""
    collected: list[dict[str, Any]] = []
    chunks_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    disconnect_event = asyncio.Event()

    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": f"/api/threads/{thread_id}/stream",
        "raw_path": f"/api/threads/{thread_id}/stream".encode(),
        "query_string": f"replay={'true' if replay else 'false'}".encode(),
        "headers": [(b"accept", b"text/event-stream")],
        "client": ("127.0.0.1", 0),
        "server": ("testserver", 80),
    }

    async def receive() -> dict[str, Any]:
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        await chunks_queue.put(message)

    async def _run() -> list[dict[str, Any]]:
        asgi_task = asyncio.create_task(app(scope, receive, send))
        trigger_task: asyncio.Task[Any] | None = None
        buffer = ""

        try:
            start_msg = await chunks_queue.get()
            assert start_msg["type"] == "http.response.start"
            assert start_msg["status"] == 200
            headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in start_msg.get("headers", [])
            }
            assert headers.get("cache-control") == "no-cache"
            assert headers.get("x-accel-buffering") == "no"

            # Wait briefly so EventSourceResponse enters subscribe_events before triggering
            await asyncio.sleep(0.05)
            trigger_task = asyncio.create_task(trigger())

            done_streaming = False
            while not done_streaming:
                msg = await chunks_queue.get()
                if msg["type"] != "http.response.body":
                    continue
                body = msg.get("body", b"")
                if body:
                    buffer += body.decode("utf-8", errors="replace").replace("\r\n", "\n")
                    while "\n\n" in buffer:
                        raw_frame, buffer = buffer.split("\n\n", 1)
                        data_lines = [
                            line[len("data:") :].strip()
                            for line in raw_frame.split("\n")
                            if line.startswith("data:")
                        ]
                        if not data_lines:
                            continue
                        try:
                            event = json.loads("\n".join(data_lines))
                        except json.JSONDecodeError:
                            continue
                        if isinstance(event, dict) and "type" in event:
                            collected.append(event)
                            if event["type"] in stop_types:
                                done_streaming = True
                                break
                if not msg.get("more_body", False):
                    break
        finally:
            disconnect_event.set()
            if trigger_task is not None:
                await trigger_task
            try:
                await asyncio.wait_for(asgi_task, timeout=5.0)
            except TimeoutError:
                asgi_task.cancel()
                await asyncio.gather(asgi_task, return_exceptions=True)

        return collected

    return await asyncio.wait_for(_run(), timeout=timeout)


@pytest.mark.asyncio
async def test_health_and_models_endpoints(
    gateway_client: tuple[httpx.AsyncClient, EngineRuntime, FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, _ = gateway_client
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-dummy-key")

    health_resp = await client.get("/api/health")
    assert health_resp.status_code == 200
    health = health_resp.json()
    assert health == {
        "status": "ok",
        "mode": "embedded",
        "sandbox_mode": "local",
        "checkpointer": "sqlite",
        "default_model_profile": "mock",
    }

    models_resp = await client.get("/api/models")
    assert models_resp.status_code == 200
    models = models_resp.json()
    assert models["default_profile"] == "mock"
    profiles_by_name = {p["name"]: p for p in models["profiles"]}
    assert profiles_by_name["mock"]["available"] is True
    assert profiles_by_name["ollama"]["available"] is True
    assert profiles_by_name["deepseek"]["available"] is False
    assert profiles_by_name["openai"]["available"] is True


@pytest.mark.asyncio
async def test_thread_crud_artifacts_traversal_and_xss_headers(
    gateway_client: tuple[httpx.AsyncClient, EngineRuntime, FastAPI],
) -> None:
    client, runtime, _ = gateway_client

    # Create thread
    create_resp = await client.post(
        "/api/threads",
        json={"title": "Security & Artifact Test", "user_id": "alice"},
    )
    assert create_resp.status_code == 201
    thread = create_resp.json()
    thread_id = thread["thread_id"]
    assert thread["title"] == "Security & Artifact Test"
    assert thread["user_id"] == "alice"

    # List threads
    list_resp = await client.get("/api/threads", params={"user_id": "alice"})
    assert list_resp.status_code == 200
    assert any(t["thread_id"] == thread_id for t in list_resp.json()["threads"])

    # Get thread detail
    detail_resp = await client.get(f"/api/threads/{thread_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["thread"]["thread_id"] == thread_id
    assert detail["messages"] == []
    assert detail["plan"] == []
    assert detail["pending_clarification"] is None
    assert isinstance(detail["recent_events"], list)

    # Empty thread artifacts gracefully returns empty lists
    empty_art = await client.get(f"/api/threads/{thread_id}/artifacts")
    assert empty_art.status_code == 200
    assert empty_art.json() == {"uploads": [], "outputs": [], "workspace": []}

    # Upload safe markdown file
    md_bytes = b"# Hello AgentFlow\nSample report notes."
    up_md = await client.post(
        f"/api/threads/{thread_id}/uploads",
        files={"file": ("notes.md", md_bytes, "text/markdown")},
    )
    assert up_md.status_code == 201
    assert up_md.json() == {
        "name": "notes.md",
        "virtual_path": "/mnt/uploads/notes.md",
        "size": len(md_bytes),
    }

    # Upload scriptable HTML & SVG files to verify XSS-safe Content-Disposition
    html_bytes = b"<html><body><script>alert(1)</script></body></html>"
    up_html = await client.post(
        f"/api/threads/{thread_id}/uploads",
        files={"file": ("payload.html", html_bytes, "text/html")},
    )
    assert up_html.status_code == 201

    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    up_svg = await client.post(
        f"/api/threads/{thread_id}/uploads",
        files={"file": ("diagram.svg", svg_bytes, "image/svg+xml")},
    )
    assert up_svg.status_code == 201

    # Reject traversal filenames on upload
    bad_upload = await client.post(
        f"/api/threads/{thread_id}/uploads",
        files={"file": ("../../etc/passwd", b"nope", "text/plain")},
    )
    assert bad_upload.status_code == 400

    # Artifacts listing reflects uploads
    art_resp = await client.get(f"/api/threads/{thread_id}/artifacts")
    assert art_resp.status_code == 200
    upload_names = {entry["name"] for entry in art_resp.json()["uploads"]}
    assert {"notes.md", "payload.html", "diagram.svg"} <= upload_names

    # Download safe .md -> inline + nosniff
    dl_md = await client.get(
        f"/api/threads/{thread_id}/artifacts/content",
        params={"path": "/mnt/uploads/notes.md"},
    )
    assert dl_md.status_code == 200
    assert dl_md.content == md_bytes
    assert dl_md.headers["content-disposition"].startswith("inline;")
    assert dl_md.headers["x-content-type-options"] == "nosniff"

    # Download .html and .svg -> forced attachment (XSS defense) + nosniff
    dl_html = await client.get(
        f"/api/threads/{thread_id}/artifacts/content",
        params={"path": "/mnt/uploads/payload.html"},
    )
    assert dl_html.status_code == 200
    assert dl_html.content == html_bytes
    assert dl_html.headers["content-disposition"].startswith("attachment;")
    assert dl_html.headers["x-content-type-options"] == "nosniff"

    dl_svg = await client.get(
        f"/api/threads/{thread_id}/artifacts/content",
        params={"path": "/mnt/uploads/diagram.svg"},
    )
    assert dl_svg.status_code == 200
    assert dl_svg.headers["content-disposition"].startswith("attachment;")
    assert dl_svg.headers["x-content-type-options"] == "nosniff"

    # Reject path traversal on content endpoint
    trav_resp = await client.get(
        f"/api/threads/{thread_id}/artifacts/content",
        params={"path": "/mnt/uploads/../../etc/passwd"},
    )
    assert trav_resp.status_code == 400

    outside_resp = await client.get(
        f"/api/threads/{thread_id}/artifacts/content",
        params={"path": "/etc/passwd"},
    )
    assert outside_resp.status_code == 400

    # Missing file on existing thread returns 404
    missing_resp = await client.get(
        f"/api/threads/{thread_id}/artifacts/content",
        params={"path": "/mnt/outputs/does_not_exist.md"},
    )
    assert missing_resp.status_code == 404

    # Nonexistent thread_id returns 404 and MUST NOT create any sandbox directory on disk
    ghost_tid = "nonexistent_thread_999"
    ghost_root = runtime.sandbox.mapper.thread_root(ghost_tid)
    assert not ghost_root.exists()
    ghost_resp = await client.get(
        f"/api/threads/{ghost_tid}/artifacts/content",
        params={"path": "/mnt/outputs/report.md"},
    )
    assert ghost_resp.status_code == 404
    assert not ghost_root.exists()

    # Oversized upload (> 20 MiB) is rejected with 413 Payload Too Large
    oversized_resp = await client.post(
        f"/api/threads/{thread_id}/uploads",
        files={"file": ("huge.bin", b"x" * (20 * 1024 * 1024 + 1), "application/octet-stream")},
    )
    assert oversized_resp.status_code == 413

    # Delete thread cleans up metadata and sandbox directory
    thread_host_root = runtime.sandbox.mapper.thread_root(thread_id)
    assert thread_host_root.exists()

    del_resp = await client.delete(f"/api/threads/{thread_id}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True}
    assert not thread_host_root.exists()

    gone_resp = await client.get(f"/api/threads/{thread_id}")
    assert gone_resp.status_code == 404


@pytest.mark.asyncio
async def test_memory_skills_and_mcp_endpoints(
    gateway_client: tuple[httpx.AsyncClient, EngineRuntime, FastAPI],
) -> None:
    client, _, _ = gateway_client

    # Memory CRUD
    create_mem = await client.post(
        "/api/memories",
        json={
            "user_id": "bob",
            "category": "preference",
            "key": "editor_theme",
            "content": "Prefers dark mode with compact tables.",
            "confidence": 0.95,
        },
    )
    assert create_mem.status_code == 200
    mem = create_mem.json()
    assert mem["user_id"] == "bob"
    assert mem["key"] == "editor_theme"

    list_mem = await client.get("/api/memories", params={"user_id": "bob"})
    assert list_mem.status_code == 200
    assert len(list_mem.json()["memories"]) == 1

    del_mem = await client.delete(f"/api/memories/{mem['id']}")
    assert del_mem.status_code == 200
    assert del_mem.json() == {"deleted": True}

    del_mem_again = await client.delete(f"/api/memories/{mem['id']}")
    assert del_mem_again.status_code == 404

    # Skills list, toggle, reload
    skills_resp = await client.get("/api/skills")
    assert skills_resp.status_code == 200
    skills = skills_resp.json()["skills"]
    skill_names = {s["name"] for s in skills}
    assert "deep-research" in skill_names
    for skill in skills:
        assert "path" in skill
        assert "source_path" not in skill

    toggle_off = await client.post(
        "/api/skills/deep-research/toggle",
        json={"enabled": False},
    )
    assert toggle_off.status_code == 200
    assert toggle_off.json()["enabled"] is False

    toggle_unknown = await client.post(
        "/api/skills/nonexistent-skill/toggle",
        json={"enabled": True},
    )
    assert toggle_unknown.status_code == 404

    reload_resp = await client.post("/api/skills/reload")
    assert reload_resp.status_code == 200
    reload_body = reload_resp.json()
    assert reload_body["reloaded"] == len(reload_body["skills"])
    assert reload_body["reloaded"] >= 1

    # Re-enable deep-research
    toggle_on = await client.post(
        "/api/skills/deep-research/toggle",
        json={"enabled": True},
    )
    assert toggle_on.status_code == 200
    assert toggle_on.json()["enabled"] is True

    # MCP servers list & reload
    mcp_list = await client.get("/api/mcp/servers")
    assert mcp_list.status_code == 200
    assert "servers" in mcp_list.json()

    mcp_reload = await client.post("/api/mcp/reload")
    assert mcp_reload.status_code == 200
    assert "servers" in mcp_reload.json()


@pytest.mark.asyncio
async def test_e2e_research_run_sse_and_artifact_download(
    gateway_client: tuple[httpx.AsyncClient, EngineRuntime, FastAPI],
) -> None:
    client, _, app = gateway_client

    create_resp = await client.post("/api/threads", json={"title": "Research Demo"})
    assert create_resp.status_code == 201
    thread_id = create_resp.json()["thread_id"]

    async def _submit() -> httpx.Response:
        resp = await client.post(
            f"/api/threads/{thread_id}/runs",
            json={
                "message": "请深度调研分析 AgentFlow 多智能体架构并生成报告",
                "user_id": "default",
                "model_profile": "mock",
            },
        )
        assert resp.status_code == 202
        body = resp.json()
        assert body["thread_id"] == thread_id
        assert body["status"] == "accepted"
        assert body["run_id"]
        return resp

    events = await _stream_sse_until(
        app,
        thread_id,
        stop_types={"done", "error"},
        trigger=_submit,
        replay=True,
        timeout=25.0,
    )

    event_types = [e["type"] for e in events]
    assert "error" not in event_types, f"Unexpected error event: {events}"
    assert "plan_update" in event_types
    assert "subagent_update" in event_types
    assert "artifact_created" in event_types
    assert "token" in event_types
    assert "done" in event_types

    # Verify generated artifact is listed and downloadable
    artifacts_resp = await client.get(f"/api/threads/{thread_id}/artifacts")
    assert artifacts_resp.status_code == 200
    output_paths = [entry["virtual_path"] for entry in artifacts_resp.json()["outputs"]]
    assert "/mnt/outputs/research_report.md" in output_paths

    report_resp = await client.get(
        f"/api/threads/{thread_id}/artifacts/content",
        params={"path": "/mnt/outputs/research_report.md"},
    )
    assert report_resp.status_code == 200
    assert report_resp.headers["content-disposition"].startswith("inline;")
    report_text = report_resp.text
    assert "AgentFlow" in report_text
    assert "/mnt/outputs" in report_text


@pytest.mark.asyncio
async def test_e2e_clarification_interrupt_resume_and_checkpoints(
    gateway_client: tuple[httpx.AsyncClient, EngineRuntime, FastAPI],
) -> None:
    client, _, app = gateway_client

    create_resp = await client.post("/api/threads", json={"title": "HITL Clarification"})
    assert create_resp.status_code == 201
    thread_id = create_resp.json()["thread_id"]

    # Step 1: Trigger clarification interrupt and consume through Step 1's terminal 'done' event
    async def _start_clarification_run() -> httpx.Response:
        resp = await client.post(
            f"/api/threads/{thread_id}/runs",
            json={
                "message": "请帮我澄清并做一次方案设计",
                "user_id": "default",
                "model_profile": "mock",
            },
        )
        assert resp.status_code == 202
        return resp

    interrupt_events = await _stream_sse_until(
        app,
        thread_id,
        stop_types={"done", "error"},
        trigger=_start_clarification_run,
        replay=True,
        timeout=20.0,
    )

    interrupt_types = [e["type"] for e in interrupt_events]
    assert "error" not in interrupt_types, f"Unexpected error event: {interrupt_events}"
    assert "clarification_required" in interrupt_types
    assert "done" in interrupt_types

    clar_event = next(e for e in interrupt_events if e["type"] == "clarification_required")
    assert clar_event["data"].get("question")
    assert isinstance(clar_event["data"].get("options"), list)

    # Verify thread snapshot reflects pending clarification
    snapshot_resp = await client.get(f"/api/threads/{thread_id}")
    assert snapshot_resp.status_code == 200
    assert snapshot_resp.json()["pending_clarification"] is not None

    # Step 2: Resume via POST /resume and stream until completion
    async def _resume() -> httpx.Response:
        resp = await client.post(
            f"/api/threads/{thread_id}/resume",
            json={
                "answer": "深度架构调研报告（含对比表格）",
                "user_id": "default",
                "model_profile": "mock",
            },
        )
        assert resp.status_code == 202
        body = resp.json()
        assert body["thread_id"] == thread_id
        assert body["status"] == "resumed"
        assert body["run_id"]
        return resp

    resume_events = await _stream_sse_until(
        app,
        thread_id,
        stop_types={"done", "error"},
        trigger=_resume,
        replay=False,
        timeout=20.0,
    )

    resume_types = [e["type"] for e in resume_events]
    assert "error" not in resume_types, f"Unexpected error event: {resume_events}"
    assert "done" in resume_types
    assert "token" in resume_types

    # Step 3: Verify LangGraph Checkpointer persisted multiple checkpoints
    cp_resp = await client.get(f"/api/threads/{thread_id}/checkpoints", params={"limit": 20})
    assert cp_resp.status_code == 200
    checkpoints = cp_resp.json()["checkpoints"]
    assert len(checkpoints) >= 2
    assert all(cp["checkpoint_id"] for cp in checkpoints)


@pytest.mark.asyncio
async def test_resume_conflict_and_cancel_endpoints(
    gateway_client: tuple[httpx.AsyncClient, EngineRuntime, FastAPI],
) -> None:
    client, _, _ = gateway_client

    create_resp = await client.post("/api/threads", json={"title": "Control Endpoints"})
    assert create_resp.status_code == 201
    thread_id = create_resp.json()["thread_id"]

    # Calling /resume on a thread that is NOT interrupted must return 409 Conflict
    conflict_resp = await client.post(
        f"/api/threads/{thread_id}/resume",
        json={"answer": "Should fail", "user_id": "default"},
    )
    assert conflict_resp.status_code == 409

    # Calling /cancel on an idle thread returns 200 with cancelled=False
    cancel_idle = await client.post(f"/api/threads/{thread_id}/cancel")
    assert cancel_idle.status_code == 200
    assert cancel_idle.json() == {"cancelled": False}

    # Calling /cancel on an unknown thread returns 404
    cancel_missing = await client.post("/api/threads/nonexistent_thread_cancel/cancel")
    assert cancel_missing.status_code == 404


async def test_github_command_sse(gateway_client, monkeypatch):
    from agentflow.tools import github

    async def fixture_snapshot(client, name):
        return f"Report for {name}"

    monkeypatch.setattr(github, "snapshot", fixture_snapshot)
    client, _, app = gateway_client
    response = await client.post("/api/threads", json={"title": "GitHub"})
    thread_id = response.json()["thread_id"]

    async def submit():
        result = await client.post(
            f"/api/threads/{thread_id}/runs",
            json={"message": "/github org/repo", "model_profile": "mock"},
        )
        assert result.status_code == 202

    events = await _stream_sse_until(app, thread_id, stop_types={"done", "error"}, trigger=submit)
    assert events[-1]["type"] == "done"
    assert any(e["type"] == "token" and "Report for org/repo" in str(e) for e in events)
