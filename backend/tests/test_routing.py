"""Routing, budgeting and verification behavior at the graph boundary."""

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from agentflow.config.settings import AgentFlowSettings, ExecutionConfig
from agentflow.engine.budget import BudgetExceeded, RunBudget
from agentflow.engine.graph import build_lead_agent_graph
from agentflow.engine.middleware.base import MiddlewareContext
from agentflow.engine.routing import calculate, decide
from agentflow.engine.subagents import SubagentManager, build_subagent_tool
from agentflow.engine.verification import checks, retry_call
from agentflow.events import EventType
from agentflow.models.mock_llm import MockDemoChatModel


@pytest.mark.parametrize(
    "strategy,query,route",
    [
        ("verified", "/github org/repo", "DIRECT_TOOL"),
        ("verified", "/kb docs how to run", "DIRECT_TOOL"),
        ("verified", "/deep org/repo", "MULTI_AGENT"),
        ("verified", "/kb docs", "CLARIFICATION"),
        ("adaptive", "research and compare architectures", "MULTI_AGENT"),
        ("adaptive", "hello", "SINGLE_AGENT"),
        ("single", "research and compare architectures", "SINGLE_AGENT"),
        ("fixed", "hello", "MULTI_AGENT"),
    ],
)
def test_routes(strategy, query, route):
    cfg = ExecutionConfig(strategy=strategy)
    decision = decide(query, cfg, {"ask_clarification", "dispatch_subagents"}, "mock")
    assert decision.route_type == route
    assert decision.model_profile == "mock"
    assert (
        decide(
            query, cfg.model_copy(update={"max_subagents": 1}), {"dispatch_subagents"}, "mock"
        ).route_type
        != "MULTI_AGENT"
    )


def test_guardrails():
    budget = RunBudget(
        ExecutionConfig(
            max_tool_calls=2,
            max_subagents=1,
            max_cost_usd=0.01,
            prices={
                "local": {
                    "input_per_million": 1,
                    "output_per_million": 3,
                    "cached_per_million": 0.5,
                    "source": "unit fixture",
                    "updated": "2026-01-01",
                }
            },
        )
    )
    budget.before_tool(1)
    with pytest.raises(BudgetExceeded):
        budget.before_tool(1)
    budget.before_tool()
    with pytest.raises(BudgetExceeded):
        budget.before_tool()
    with pytest.raises(BudgetExceeded):
        budget.before_model("unknown")
    budget.before_model("local")
    report = budget.usage(
        "local",
        AIMessage(
            content="ok",
            usage_metadata={
                "input_tokens": 10000,
                "output_tokens": 1000,
                "total_tokens": 11000,
                "input_token_details": {"cache_read": 2000},
            },
        ),
    )
    assert report["cost_usd"] == pytest.approx(0.012)
    with pytest.raises(BudgetExceeded):
        budget.before_model("local")
    budget = RunBudget(ExecutionConfig(max_tokens=10))
    assert budget.usage("mock", AIMessage(content="ok"))["cost_usd"] is None
    with pytest.raises(BudgetExceeded):
        budget.before_model("mock")


@pytest.mark.parametrize(
    "expression", ["1/0", "2**100", "open('x')", "5//2", "5%2", "0x15", "9" * 257]
)
def test_invalid_math(expression):
    assert calculate.invoke({"expression": expression}).startswith("Error:")


def context(tmp_path, events, **options):
    async def emit(kind, data):
        events.append((kind, data))

    settings = AgentFlowSettings(execution=ExecutionConfig(**options))
    settings.sandbox.workspace_root = str(tmp_path)
    return MiddlewareContext(
        thread_id="tests", user_id="default", run_id="run", settings=settings, emit_event=emit
    )


async def run(query, ctx, tools):
    graph = build_lead_agent_graph(model=MockDemoChatModel(), tools=tools, ctx=ctx)
    return await graph.ainvoke({"messages": [HumanMessage(content=query)]})


async def test_read_retry_and_format_repair(tmp_path):
    calls = []

    @tool
    def read_file(path: str) -> str:
        """Fetch a test file."""
        calls.append(path)
        if not path.startswith("/mnt/"):
            return "Error: invalid virtual root"
        return '\x60\x60\x60json\n{"ok":true}\n\x60\x60\x60'

    events = []
    result = await run(
        "/read-json uploads/input.json", context(tmp_path, events, max_retries=2), [read_file]
    )
    assert calls == ["uploads/input.json", "/mnt/uploads/input.json"]
    assert result["messages"][-1].content == '{"ok":true}'
    assert result["verification"]["retry_count"] == 2
    assert not result["verification"]["initial_passed"]
    assert result["verification"]["passed"]
    assert [d["token"] for kind, d in events if kind == EventType.TOKEN] == ['{"ok":true}']
    for opts in [{"strategy": "adaptive"}, {"max_tool_calls": 1}, {"max_retries": 0}]:
        result = await run("/read uploads/input.json", context(tmp_path, [], **opts), [read_file])
        assert result["verification"]["retry_count"] == 0
        assert not result["verification"]["passed"]


async def test_timeout_retry_is_partial(tmp_path):
    calls = []

    @tool
    async def knowledge_search(base_id: str, query: str) -> str:
        """Fetch test evidence."""
        calls.append(query)
        if len(calls) > 1:
            await asyncio.sleep(1)
        return "Error: timed out"

    result = await run(
        "/kb docs test", context(tmp_path, [], repair_seconds=0.02), [knowledge_search]
    )
    assert len(calls) == 2
    assert not result["verification"]["passed"]
    assert "Partial result" in result["messages"][-1].content


async def test_workers_share_usage(tmp_path):
    events = []
    ctx = context(tmp_path, events, strategy="fixed")
    manager = SubagentManager(ctx.settings)
    try:
        dispatch = build_subagent_tool(
            manager, thread_id="tests", run_id="run", emit_event=ctx.emit_event
        )
        result = await run("/calc 0.1 + 0.2", ctx, [dispatch])
        assert result["messages"][-1].content == "0.3"
        assert result["verification"]["passed"]
        usage = [d for _, d in events if d.get("action") == "usage"]
        assert len({d["subagent_id"] for d in usage}) == 2
        assert all(d["model"] == "agentflow-demo-v1" and d["input_tokens"] is None for d in usage)
    finally:
        manager.shutdown(wait=False)


async def test_router_fallback(monkeypatch, tmp_path):
    def broken(*args):
        raise RuntimeError("unavailable")

    monkeypatch.setattr("agentflow.engine.graph.decide", broken)
    result = await run("hello", context(tmp_path, []), [])
    assert result["route"]["reason_summary"] == "router fallback"
    assert result["messages"][-1].content


def test_checks_and_no_write_replay(tmp_path):
    ctx = context(tmp_path, [])
    msg = ToolMessage(content="Error: failed", name="write_file", tool_call_id="1")
    assert retry_call("/read uploads/out.txt", [msg]) is None
    assert "missing_artifact" in checks("create /mnt/outputs/file.csv", "done", [msg], ctx)
    assert "missing_fields" in checks("JSON only required fields: id,name", '{"id":1}', [], ctx)
    source = "https://github.com/test/demo/blob/" + "a" * 40 + "/app.py#L3"
    evidence = ToolMessage(
        content=source,
        name="github_deep",
        tool_call_id="2",
        additional_kwargs={"verified_sources": [source]},
    )
    assert "unpinned_citation" in checks(
        "explain", source + " " + source.replace("a" * 40, "main"), [evidence], ctx
    )
    untrusted = ToolMessage(content=source, name="knowledge_search", tool_call_id="3")
    assert "unsupported_citation" in checks("explain", source, [untrusted], ctx)
    assert checks("explain", source, [evidence], ctx) == []
    assert "unsupported_citation" in checks("explain", source + "0", [evidence], ctx)
    assert "numeric_mismatch" in checks("/calc 12/2", "7", [], ctx)


def test_matching_workers_and_resume():
    from agentflow.engine.routing import current_turn, planned_response

    workers = [
        decide(
            "research and compare", ExecutionConfig(strategy=s), {"dispatch_subagents"}, "mock"
        ).selected_agents
        for s in ("fixed", "adaptive")
    ]
    assert workers[0] == workers[1] == ["researcher", "analyst"]
    messages = [
        HumanMessage(content="/kb engineering"),
        ToolMessage(content="SQLite", name="ask_clarification", tool_call_id="a"),
    ]
    assert current_turn(messages)[0] == "/kb engineering SQLite"
    assert planned_response(messages, {}).tool_calls[0]["args"] == {
        "base_id": "engineering",
        "query": "SQLite",
    }


async def test_citations_checked_against_actual_snapshot(tmp_path):
    from agentflow.engine.verification import verified_sources
    from agentflow.rag.store import IndexStore

    ctx = context(tmp_path, [])
    ctx.settings.persistence.sqlite_path = str(tmp_path / "test.db")
    sha = "a" * 40
    IndexStore(ctx.settings, ctx.user_id).snapshot(
        "base", "org/repo", sha, "report", {"real.py": ("b" * 40, "x = 1")}
    )
    prefix = f"https://github.com/org/repo/blob/{sha}/"
    source = prefix + "real.py#L1"
    text = " ".join([source, prefix + "real.py#L2", prefix + "fake.py#L1"])
    assert await verified_sources("github_deep", text, ctx) == {"verified_sources": [source]}
