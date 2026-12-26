import json
from types import SimpleNamespace

import pytest

from agentflow.config.settings import PersistenceConfig
from agentflow.events import AgentEvent
from agentflow.observability import Trace
from agentflow.observability.store import TraceStore


def sample():
    cmd = SimpleNamespace(
        resume_payload=None,
        thread_id="thread",
        user_id="a",
        run_id="run",
        message="/deep example/test",
    )
    trace = Trace(cmd, "demo", "verified")

    def send(kind, **data):
        trace.observe(AgentEvent(thread_id="thread", run_id="run", type=kind, data=data))

    send("run_started")
    send("thinking", content="secret")
    send("token", token="secret")
    send("middleware_event", action="route", route_type="MULTI_AGENT", complexity_level="complex")
    send("subagent_update", subagent_id="s", status="running", profile="general", title="secret")
    send(
        "tool_start",
        tool_call_id="call",
        tool_name="read_file",
        subagent_id="s",
        tool_args={"password": "secret"},
    )
    send(
        "tool_end",
        tool_call_id="call",
        tool_name="read_file",
        subagent_id="s",
        output_preview="secret",
    )
    send(
        "middleware_event",
        action="usage",
        model="demo",
        input_tokens=4,
        output_tokens=5,
        cost_usd=0.03,
    )
    send("middleware_event", action="verification", passed=False, retry_count=1, issues=["secret"])
    send("done", status="partial")
    return trace


async def test_trace_history(tmp_path):
    config = PersistenceConfig(sqlite_path=str(tmp_path / "base.db"))
    store = TraceStore(config)
    t = sample()
    await store.save(t)
    await store.save(t)
    assert await store.recent("b", 10) == []
    [row] = await TraceStore(config).recent("a", 10)
    assert "secret" not in json.dumps(row)
    assert row["agent_count"] == 2 and row["route"] == "MULTI_AGENT"
    assert row["total_tokens"] == 9 and row["cost_usd"] == pytest.approx(0.03)
    assert row["failure"] == "verification" and row["retry_count"] == 1
    assert row["first_token_ms"] is not None
    assert row["cache_tokens"] is None
    tool = next(s for s in row["spans"] if s["kind"] == "tool_start")
    assert tool["parent_span_id"] == row["spans"][2]["span_id"]


async def test_unavailable_store(monkeypatch, caplog):
    store = TraceStore(PersistenceConfig())

    def fail():
        raise OSError("secret")

    monkeypatch.setattr(store, "_connect", fail)
    await store.save(sample())
    assert "unaffected" in caplog.text and "secret" not in caplog.text
