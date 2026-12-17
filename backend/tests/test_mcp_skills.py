"""Unit tests for MCP integration (real stdio demo_server), SkillsRegistry, and built-in tools."""

from __future__ import annotations

import asyncio
import json
import socket
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from agentflow.config.settings import BACKEND_ROOT, SearchConfig
from agentflow.mcp import MCPManager
from agentflow.skills import SkillsRegistry
from agentflow.tools import (
    PlanStep,
    SSRFError,
    build_clarification_tool,
    build_planning_tool,
    build_search_tools,
    validate_safe_url,
)
from agentflow.tools.search import MAX_RESPONSE_BYTES

# ---------------------------------------------------------------------------
# MCP real stdio integration tests (including cross-task reload/close)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_manager_real_stdio_demo_server_error_isolation_and_cross_task_close(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-leak")
    monkeypatch.setenv("AGENTFLOW_POSTGRES_DSN", "postgresql://secret@host/db")

    cfg_file = tmp_path / "mcp_config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "servers": {
                    "agentflow-demo": {
                        "transport": "stdio",
                        "command": "python",
                        "args": ["-m", "agentflow.mcp.servers.demo_server"],
                        "env": {"DEMO_CUSTOM_FLAG": "1"},
                        "enabled": True,
                        "description": "Local demo stdio MCP server",
                    },
                    "broken-server": {
                        "transport": "stdio",
                        "command": "definitely_nonexistent_binary_xyz_12345",
                        "args": [],
                        "enabled": True,
                        "description": "Intentionally broken server to test error isolation",
                    },
                    "disabled-server": {
                        "transport": "stdio",
                        "command": "python",
                        "args": [],
                        "enabled": False,
                        "description": "Disabled server",
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    # Verify stdio env sanitization strips secrets while keeping explicit cfg.env
    sanitized_env = MCPManager._build_stdio_env({"DEMO_CUSTOM_FLAG": "1"})
    assert "OPENAI_API_KEY" not in sanitized_env
    assert "AGENTFLOW_POSTGRES_DSN" not in sanitized_env
    assert sanitized_env["DEMO_CUSTOM_FLAG"] == "1"

    manager = MCPManager(cfg_file)
    try:
        statuses = await manager.connect_all()
        by_name = {s.name: s for s in statuses}

        assert by_name["agentflow-demo"].connected is True
        assert by_name["agentflow-demo"].error is None
        assert by_name["broken-server"].connected is False
        assert by_name["broken-server"].error is not None
        assert by_name["disabled-server"].enabled is False
        assert by_name["disabled-server"].connected is False

        tools = {t.name: t for t in manager.get_tools()}
        assert "mcp__agentflow-demo__calculate_stats" in tools
        assert "mcp__agentflow-demo__get_utc_time" in tools
        assert "mcp__agentflow-demo__lookup_platform_docs" in tools

        # 1. Test calculate_stats (valid + NaN rejection)
        stats_raw = await tools["mcp__agentflow-demo__calculate_stats"].ainvoke(
            {"numbers": [10.0, 20.0, 30.0, 40.0]}
        )
        stats = json.loads(stats_raw)
        assert stats["count"] == 4
        assert stats["mean"] == 25.0
        assert stats["median"] == 25.0
        assert stats["min"] == 10.0
        assert stats["max"] == 40.0
        assert stats["stdev"] > 0

        # 2. Test get_utc_time
        utc_raw = await tools["mcp__agentflow-demo__get_utc_time"].ainvoke({})
        parsed_dt = datetime.fromisoformat(utc_raw.strip())
        assert parsed_dt.tzinfo is not None

        # 3. Test lookup_platform_docs
        docs_raw = await tools["mcp__agentflow-demo__lookup_platform_docs"].ainvoke(
            {"topic": "sandbox"}
        )
        assert "VirtualPathMapper" in docs_raw

        # 4. Regression test [C1]: reload() and close() from SEPARATE asyncio Tasks
        #    must cleanly stop owner tasks without AnyIO cross-task aclose errors.
        reloaded = await asyncio.create_task(manager.reload())
        assert any(s.name == "agentflow-demo" and s.connected for s in reloaded)
        assert len(manager.list_servers()) == 3

        await asyncio.create_task(manager.close())
        assert manager.get_tools() == []
    finally:
        await manager.close()


def test_demo_server_calculate_stats_rejects_non_finite() -> None:
    from agentflow.mcp.servers.demo_server import calculate_stats

    nan_res = calculate_stats([1.0, float("nan"), 3.0])
    assert "error" in nan_res
    inf_res = calculate_stats([1.0, float("inf")])
    assert "error" in inf_res


# ---------------------------------------------------------------------------
# SkillsRegistry progressive disclosure tests
# ---------------------------------------------------------------------------


def test_skills_registry_builtin_skills_progressive_disclosure() -> None:
    skills_dir = BACKEND_ROOT / "skills"
    registry = SkillsRegistry([skills_dir])

    skills = registry.list_skills()
    names = [m.name for m in skills]
    assert "deep-research" in names
    assert "data-analysis" in names
    assert "report-writing" in names

    # Relative source_path avoids exposing raw absolute host paths
    for meta in skills:
        assert not Path(meta.source_path).is_absolute()
        assert meta.source_path.endswith("/SKILL.md")

    # Progressive disclosure: catalog contains metadata, NOT full markdown bodies
    catalog = registry.render_prompt_catalog()
    assert "deep-research" in catalog
    assert "data-analysis" in catalog
    assert "report-writing" in catalog
    assert "## Stage 1: Clarify & Plan" not in catalog
    assert "## Recommended Document Structure" not in catalog

    # Dynamic loading tool returns full body and invokes callback
    loaded_events: list[str] = []
    load_tool = registry.build_load_skill_tool(
        on_skill_loaded=lambda meta: loaded_events.append(meta.name)
    )
    full_text = load_tool.invoke({"skill_name": "deep-research"})
    assert "Skill Loaded: deep-research" in full_text
    assert "Stage 1: Clarify & Plan" in full_text
    assert loaded_events == ["deep-research"]

    # Toggling a skill off hides it from catalog and blocks loading
    updated = registry.toggle_skill("data-analysis", False)
    assert updated.enabled is False
    assert "data-analysis" not in registry.render_prompt_catalog()
    blocked_msg = load_tool.invoke({"skill_name": "data-analysis"})
    assert "disabled" in blocked_msg.lower()


def test_skills_registry_dynamic_reload(tmp_path: Path) -> None:
    registry = SkillsRegistry([tmp_path])
    assert registry.list_skills() == []

    skill_dir = tmp_path / "custom-audit"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\nname: custom-audit\ndescription: Custom security audit checklist\ntags: [security]\n---\n\n# Audit Steps\n1. Check auth.\n",
        encoding="utf-8",
    )

    registry.reload()
    doc = registry.get_skill("custom-audit")
    assert doc is not None
    assert doc.metadata.tags == ["security"]
    assert "Check auth." in doc.body


# ---------------------------------------------------------------------------
# Built-in tools tests: SSRF, DNS pinning, redirect & size caps, planning, clarification
# ---------------------------------------------------------------------------


def test_ssrf_validation_blocks_private_nat64_ports_and_local_targets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocked_urls = [
        "file:///etc/passwd",
        "ftp://example.com/file",
        "http://localhost/admin",
        "http://sub.localhost/test",
        "http://127.0.0.1:8000/health",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]/secret",
        "http://[64:ff9b::127.0.0.1]/nat64",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://172.16.0.10/secret",
        "http://192.168.1.1/router",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://0.0.0.0/",
        "http://example.com:99999/bad-port",
    ]
    for bad_url in blocked_urls:
        with pytest.raises(SSRFError):
            validate_safe_url(bad_url)

    # DNS rebinding / private IP resolution must also be rejected
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.30.40", port))],
    )
    with pytest.raises(SSRFError):
        validate_safe_url("https://internal-alias.example.com/data")

    # Public IP resolution passes
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    assert validate_safe_url("https://example.com/page") == "https://example.com/page"


def _make_stream_response(
    status_code: int,
    headers: dict[str, str],
    chunks: list[bytes],
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers
    resp.raise_for_status.return_value = None
    resp.iter_bytes.return_value = iter(chunks)
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = None
    return resp


def test_search_and_fetch_webpage_pinned_redirect_and_size_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = {t.name: t for t in build_search_tools(SearchConfig(provider="duckduckgo", max_results=3))}
    assert set(tools.keys()) == {"web_search", "fetch_webpage"}

    # Mock DuckDuckGo search
    with patch(
        "agentflow.tools.search._search_duckduckgo",
        return_value=[
            {
                "title": "LangGraph Docs",
                "url": "https://langchain-ai.github.io/langgraph/",
                "snippet": "Build resilient stateful multi-agent graphs.",
            }
        ],
    ):
        search_out = tools["web_search"].invoke({"query": "LangGraph"})
        assert "LangGraph Docs" in search_out
        assert "https://langchain-ai.github.io/langgraph/" in search_out

    # Direct SSRF blocked cleanly
    ssrf_out = tools["fetch_webpage"].invoke({"url": "http://127.0.0.1:8080/secret"})
    assert "Blocked by SSRF policy" in ssrf_out

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )

    # 1. Public HTML fetch verifies pinned IP URL, Host header, SNI, and trust_env=False
    html_bytes = (
        b"<html><head><title>Demo Page</title><script>var x=1;</script></head>"
        b"<body><h1>Hello AgentFlow</h1><p>Clean extracted paragraph.</p></body></html>"
    )
    fake_client = MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.__exit__.return_value = None
    fake_client.stream.return_value = _make_stream_response(
        200,
        {"content-type": "text/html; charset=utf-8"},
        [html_bytes],
    )

    with patch("agentflow.tools.search.httpx.Client", return_value=fake_client) as mock_client_cls:
        page_out = tools["fetch_webpage"].invoke({"url": "https://example.com/demo"})
        assert "Title: Demo Page" in page_out
        assert "Hello AgentFlow" in page_out
        assert "var x=1;" not in page_out

        # Verify proxy bypass protection & DNS-pinned request
        assert mock_client_cls.call_args.kwargs["trust_env"] is False
        stream_call = fake_client.stream.call_args
        assert stream_call.args[1] == "https://93.184.216.34/demo"
        assert stream_call.kwargs["headers"]["Host"] == "example.com"
        assert stream_call.kwargs["extensions"] == {"sni_hostname": "example.com"}

    # 2. Regression test [C3]: 302 redirect to http://127.0.0.1 MUST be blocked by SSRF policy
    redirect_client = MagicMock()
    redirect_client.__enter__.return_value = redirect_client
    redirect_client.__exit__.return_value = None
    redirect_client.stream.return_value = _make_stream_response(
        302,
        {"location": "http://127.0.0.1/admin"},
        [],
    )
    with patch("agentflow.tools.search.httpx.Client", return_value=redirect_client):
        redir_out = tools["fetch_webpage"].invoke({"url": "https://example.com/bounce"})
        assert "Blocked by SSRF policy" in redir_out

    # 3. Regression test [M16]: 2 MiB response byte cap stops streaming cleanly
    oversize_client = MagicMock()
    oversize_client.__enter__.return_value = oversize_client
    oversize_client.__exit__.return_value = None
    oversize_client.stream.return_value = _make_stream_response(
        200,
        {"content-type": "text/plain"},
        [b"X" * (1024 * 1024) for _ in range(4)],  # 4 MiB stream
    )
    with patch("agentflow.tools.search.httpx.Client", return_value=oversize_client):
        cap_out = tools["fetch_webpage"].invoke({"url": "https://example.com/huge", "max_chars": 500})
        assert f"response capped at {MAX_RESPONSE_BYTES} bytes" in cap_out


def test_planning_and_clarification_tools() -> None:
    captured_plans: list[list[PlanStep]] = []
    plan_tool = build_planning_tool(on_plan_update=captured_plans.append)

    out = plan_tool.invoke(
        {
            "steps": [
                {"id": "1", "title": "Inspect workspace", "status": "completed"},
                {"id": "2", "title": "Draft report", "status": "in_progress", "notes": "50% done"},
            ]
        }
    )
    assert "Plan updated (2 steps)" in out
    assert len(captured_plans) == 1
    assert captured_plans[0][0].status == "completed"
    assert captured_plans[0][1].notes == "50% done"

    # Malformed plan step returns clean actionable error instead of raising
    bad_out = plan_tool.invoke({"steps": [{"id": "1", "title": "Oops", "status": "invalid_state"}]})
    assert bad_out.startswith("Error: Invalid plan payload:")

    # Clarification tool is a clean schema/stub (single-owner interrupt lives in ClarificationMiddleware)
    clarify_tool = build_clarification_tool()
    marker_raw = clarify_tool.invoke(
        {
            "question": "Which output format do you prefer?",
            "options": ["深度架构调研报告", "快速精简要点总结"],
        }
    )
    marker = json.loads(marker_raw)
    assert marker["type"] == "clarification_required"
    assert marker["question"] == "Which output format do you prefer?"
    assert marker["options"] == ["深度架构调研报告", "快速精简要点总结"]
