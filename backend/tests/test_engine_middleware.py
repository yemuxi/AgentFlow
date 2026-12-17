"""Comprehensive unit & integration tests for AgentFlow Engine, Middleware Chain, and EngineRuntime."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import patch

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict, Field

from agentflow.bus.memory_bus import InMemoryEventBus
from agentflow.config.settings import AgentFlowSettings, ModelProfile
from agentflow.engine.middleware import (
    ClarificationMiddleware,
    ContextCompressionMiddleware,
    DanglingToolCallFixMiddleware,
    LoopDetectionMiddleware,
    MiddlewareChain,
    MiddlewareContext,
    TaskPlanningMiddleware,
    ToolCallRequest,
)
from agentflow.engine.runner import EngineRuntime
from agentflow.engine.state import AgentState
from agentflow.events import AgentEvent, EventType
from agentflow.models.mock_llm import MockDemoChatModel
from agentflow.persistence.memory_store import MemoryItem
from agentflow.tools.planning import build_planning_tool


def _make_ctx(
    events: list[tuple[EventType, dict[str, Any]]],
    *,
    settings: AgentFlowSettings | None = None,
    thread_id: str = "t-test",
    user_id: str = "u-test",
    run_id: str = "r-test",
    model_profile: str | None = None,
) -> MiddlewareContext:
    async def _emit(event_type: EventType, data: dict[str, Any]) -> None:
        events.append((event_type, data))

    return MiddlewareContext(
        thread_id=thread_id,
        user_id=user_id,
        run_id=run_id,
        settings=settings or AgentFlowSettings(),
        emit_event=_emit,
        model_profile=model_profile,
    )


def _make_runtime_settings(tmp_path: Path) -> AgentFlowSettings:
    db_path = tmp_path / "agentflow.db"
    ws_root = tmp_path / "workspaces"
    mcp_path = tmp_path / "nonexistent_mcp.json"
    skills_dir = Path(__file__).resolve().parents[1] / "skills"
    return AgentFlowSettings.model_validate(
        {
            "mode": "embedded",
            "models": {"default_profile": "mock"},
            "sandbox": {"mode": "local", "workspace_root": str(ws_root)},
            "persistence": {
                "checkpointer_backend": "sqlite",
                "sqlite_path": str(db_path),
                "memory_debounce_seconds": 0.05,
            },
            "mcp": {"config_path": str(mcp_path)},
            "skills": {"directories": [str(skills_dir)]},
        }
    )


class _CountingSummarizerModel(BaseChatModel):
    """Counts summarizer invocations to verify persisted watermark avoids re-compression."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    calls: list[int] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "counting-summarizer"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls.append(len(messages))
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content="[Compressed Context Summary] Concise summary of older turns."
                    )
                )
            ]
        )

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._generate(messages, stop=stop)


# ---------------------------------------------------------------------------
# 1. DanglingToolCallFixMiddleware
# ---------------------------------------------------------------------------


async def test_dangling_tool_call_fix_repairs_orphans_and_emits_event() -> None:
    events: list[tuple[EventType, dict[str, Any]]] = []
    ctx = _make_ctx(events)
    mw = DanglingToolCallFixMiddleware()

    messages: list[BaseMessage] = [
        HumanMessage(content="Run two tools"),
        AIMessage(
            content="",
            tool_calls=[
                {"name": "list_dir", "args": {"path": "/mnt/workspace"}, "id": "call_ok"},
                {"name": "read_file", "args": {"path": "/mnt/workspace/a.txt"}, "id": "call_orphan"},
            ],
        ),
        ToolMessage(content="[]", tool_call_id="call_ok", name="list_dir"),
        HumanMessage(content="Continue please"),
    ]

    repaired = await mw.before_model(messages, AgentState(), ctx)

    assert len(repaired) == 5
    synthetic = repaired[3]
    assert isinstance(synthetic, ToolMessage)
    assert synthetic.tool_call_id == "call_orphan"
    assert synthetic.name == "read_file"
    assert synthetic.additional_kwargs.get("synthetic_dangling_fix") is True
    assert isinstance(repaired[4], HumanMessage)

    assert len(events) == 1
    assert events[0][0] == EventType.MIDDLEWARE_EVENT
    assert events[0][1]["action"] == "repaired_dangling_tool_calls"
    assert events[0][1]["tool_call_ids"] == ["call_orphan"]


async def test_dangling_tool_call_fix_noop_when_balanced() -> None:
    events: list[tuple[EventType, dict[str, Any]]] = []
    ctx = _make_ctx(events)
    mw = DanglingToolCallFixMiddleware()

    messages: list[BaseMessage] = [
        HumanMessage(content="Hi"),
        AIMessage(
            content="",
            tool_calls=[{"name": "list_dir", "args": {}, "id": "call_1"}],
        ),
        ToolMessage(content="ok", tool_call_id="call_1", name="list_dir"),
        AIMessage(content="Done"),
    ]

    repaired = await mw.before_model(messages, AgentState(), ctx)
    assert len(repaired) == len(messages)
    assert events == []


# ---------------------------------------------------------------------------
# 2. ContextCompressionMiddleware (Pair Preservation + Persisted Watermark)
# ---------------------------------------------------------------------------


async def test_context_compression_triggers_summary_and_preserves_tool_call_pairs() -> None:
    events: list[tuple[EventType, dict[str, Any]]] = []
    ctx = _make_ctx(events)
    mw = ContextCompressionMiddleware(
        model=MockDemoChatModel(),
        enabled=True,
        max_context_tokens=120,
        trigger_ratio=0.5,
        keep_recent_messages=3,
    )

    # Construct conversation where `len(conv) - keep_recent` lands directly on a ToolMessage!
    filler = "Detailed technical context about LangGraph checkpoints and sandbox isolation. " * 6
    messages: list[BaseMessage] = [
        SystemMessage(content="Lead system prompt"),
        HumanMessage(content=f"Turn 1: {filler}"),
        AIMessage(content=f"Answer 1: {filler}"),
        HumanMessage(content=f"Turn 2: {filler}"),
        AIMessage(content=f"Answer 2: {filler}"),
        HumanMessage(content="Run sandbox check"),
        AIMessage(
            content="",
            tool_calls=[{"name": "list_dir", "args": {"path": "/mnt/workspace"}, "id": "call_pair"}],
        ),
        # Index -3 from end -> naive keep_recent=3 would split this ToolMessage from its AIMessage!
        ToolMessage(content="['file1.txt']", tool_call_id="call_pair", name="list_dir"),
        AIMessage(content="Found file1.txt"),
        HumanMessage(content="Summarize findings"),
    ]

    compressed = await mw.before_model(messages, AgentState(compression_count=0), ctx)

    # Leading SystemMessage + summary SystemMessage + preserved recent tail (starting at AIMessage)
    assert isinstance(compressed[0], SystemMessage)
    assert compressed[0].content == "Lead system prompt"
    assert isinstance(compressed[1], SystemMessage)
    assert compressed[1].additional_kwargs.get("is_context_summary") is True
    assert "Compressed Context Summary" in str(compressed[1].content)

    # Verify the first kept non-summary message is NOT an orphaned ToolMessage
    kept_tail = compressed[2:]
    assert not isinstance(kept_tail[0], ToolMessage)
    assert isinstance(kept_tail[0], AIMessage)
    assert kept_tail[0].tool_calls[0]["id"] == "call_pair"
    assert isinstance(kept_tail[1], ToolMessage)
    assert kept_tail[1].tool_call_id == "call_pair"

    assert ctx.extra["compression_count"] == 1
    assert ctx.extra["compressed_until_index"] == 5
    assert "Compressed Context Summary" in ctx.extra["context_summary"]
    assert any(
        ev_type == EventType.MIDDLEWARE_EVENT and payload.get("action") == "compressed_context"
        for ev_type, payload in events
    )


async def test_context_compression_persisted_watermark_avoids_recompression_on_next_step() -> None:
    events: list[tuple[EventType, dict[str, Any]]] = []
    summarizer = _CountingSummarizerModel()
    mw = ContextCompressionMiddleware(
        model=summarizer,
        enabled=True,
        max_context_tokens=160,
        trigger_ratio=0.5,
        keep_recent_messages=3,
    )

    filler = "Verbose historical details about architecture decisions and benchmarks. " * 6
    messages: list[BaseMessage] = [
        SystemMessage(content="Lead system prompt"),
        HumanMessage(content=f"Turn 1: {filler}"),
        AIMessage(content=f"Answer 1: {filler}"),
        HumanMessage(content=f"Turn 2: {filler}"),
        AIMessage(content=f"Answer 2: {filler}"),
        HumanMessage(content="Short question"),
        AIMessage(content="Short answer"),
        HumanMessage(content="Next step"),
    ]

    # Step 1: exceeds token threshold -> invokes summarizer ONCE and records watermark
    ctx1 = _make_ctx(events)
    state1 = AgentState(compression_count=0, context_summary="", compressed_until_index=0)
    out1 = await mw.before_model(messages, state1, ctx1)
    assert len(summarizer.calls) == 1
    assert ctx1.extra["compression_count"] == 1
    watermark = ctx1.extra["compressed_until_index"]
    summary = ctx1.extra["context_summary"]
    assert watermark > 0
    assert summary

    # Step 2: simulate persisted AgentState with one more small message appended
    ctx2 = _make_ctx(events)
    state2 = AgentState(
        compression_count=1,
        context_summary=summary,
        compressed_until_index=watermark,
    )
    messages_step2 = [*messages, AIMessage(content="Tiny follow-up")]
    out2 = await mw.before_model(messages_step2, state2, ctx2)

    # Summarizer MUST NOT be invoked a second time!
    assert len(summarizer.calls) == 1
    assert isinstance(out2[1], SystemMessage)
    assert out2[1].additional_kwargs.get("is_context_summary") is True
    assert len(out2) == len(out1) + 1


# ---------------------------------------------------------------------------
# 3. LoopDetectionMiddleware
# ---------------------------------------------------------------------------


async def test_loop_detection_warns_then_circuit_breaks_without_calling_next() -> None:
    events: list[tuple[EventType, dict[str, Any]]] = []
    ctx = _make_ctx(events)
    mw = LoopDetectionMiddleware(enabled=True, window_size=8, warn_threshold=2, hard_limit=3)
    chain = MiddlewareChain([mw])

    call_count = 0

    async def _execute_tool(req: ToolCallRequest) -> ToolMessage:
        nonlocal call_count
        call_count += 1
        return ToolMessage(
            content=f"dir-listing-{call_count}",
            tool_call_id=req.tool_call_id,
            name=req.tool_name,
        )

    state: AgentState = AgentState(loop_history=[])

    # Call 1: normal execution
    res1 = await chain.run_wrap_tool_call(
        ToolCallRequest("list_dir", {"path": "/mnt/workspace"}, "c1", state),
        _execute_tool,
        ctx,
    )
    assert call_count == 1
    assert "LoopDetection" not in str(res1.content)

    # Call 2: warn_threshold reached -> executes tool + appends steering warning
    res2 = await chain.run_wrap_tool_call(
        ToolCallRequest("list_dir", {"path": "/mnt/workspace"}, "c2", state),
        _execute_tool,
        ctx,
    )
    assert call_count == 2
    assert "[LoopDetection Warning]" in str(res2.content)
    assert res2.additional_kwargs.get("loop_warning") is True

    # Call 3: hard_limit reached -> circuit breaker short-circuits WITHOUT invoking _execute_tool
    res3 = await chain.run_wrap_tool_call(
        ToolCallRequest("list_dir", {"path": "/mnt/workspace"}, "c3", state),
        _execute_tool,
        ctx,
    )
    assert call_count == 2  # Still 2! Tool was NOT executed!
    assert "[LoopDetection Circuit Breaker]" in str(res3.content)
    assert res3.additional_kwargs.get("loop_circuit_broken") is True

    actions = [payload.get("action") for _, payload in events]
    assert "loop_warning" in actions
    assert "circuit_breaker_triggered" in actions


# ---------------------------------------------------------------------------
# 4. TaskPlanningMiddleware
# ---------------------------------------------------------------------------


async def test_task_planning_middleware_updates_plan_and_injects_checklist() -> None:
    events: list[tuple[EventType, dict[str, Any]]] = []
    ctx = _make_ctx(events)
    mw = TaskPlanningMiddleware(enabled=True)
    chain = MiddlewareChain([mw])
    planning_tool = build_planning_tool()

    state: AgentState = AgentState(plan=[])
    steps_payload = [
        {"id": "1", "title": "Inspect codebase", "status": "completed"},
        {"id": "2", "title": "Implement engine", "status": "in_progress"},
    ]

    async def _exec(req: ToolCallRequest) -> ToolMessage:
        out = await planning_tool.ainvoke(req.tool_args)
        return ToolMessage(content=str(out), tool_call_id=req.tool_call_id, name=req.tool_name)

    await chain.run_wrap_tool_call(
        ToolCallRequest("update_plan", {"steps": steps_payload}, "c_plan", state),
        _exec,
        ctx,
    )

    assert len(state["plan"]) == 2
    assert ctx.extra["latest_plan"][1]["status"] == "in_progress"
    assert any(ev_type == EventType.PLAN_UPDATE for ev_type, _ in events)

    # Now verify before_model injects the checklist into SystemMessage
    msgs = await mw.before_model(
        [SystemMessage(content="Base system"), HumanMessage(content="Next step")],
        state,
        ctx,
    )
    assert "## Current Execution Plan" in str(msgs[0].content)
    assert "Implement engine" in str(msgs[0].content)


# ---------------------------------------------------------------------------
# 5. ClarificationMiddleware (sibling strip + real LangGraph interrupt/resume)
# ---------------------------------------------------------------------------


async def test_clarification_middleware_strips_sibling_tool_calls() -> None:
    events: list[tuple[EventType, dict[str, Any]]] = []
    ctx = _make_ctx(events)
    mw = ClarificationMiddleware(enabled=True)

    ai_msg = AIMessage(
        content="",
        tool_calls=[
            {"name": "write_file", "args": {"path": "/mnt/outputs/x.txt", "content": "hi"}, "id": "c1"},
            {"name": "ask_clarification", "args": {"question": "Which option?"}, "id": "c2"},
        ],
    )
    cleaned = await mw.after_model(ai_msg, AgentState(), ctx)
    assert len(cleaned.tool_calls) == 1
    assert cleaned.tool_calls[0]["name"] == "ask_clarification"
    assert events[0][1]["action"] == "stripped_sibling_tool_calls"


async def test_clarification_interrupt_emits_once_and_resumes_cleanly(tmp_path: Path) -> None:
    settings = _make_runtime_settings(tmp_path)
    bus = InMemoryEventBus()
    runtime = EngineRuntime(settings, bus=bus)
    await runtime.start(start_worker=True)
    try:
        thread_id = "thread_clarify_test"
        await runtime.thread_store.create_thread(thread_id, user_id="alice")

        # Subscribe before submitting run so we capture every live event
        run1_events: list[AgentEvent] = []

        async def _watch_run1() -> None:
            async for ev in bus.subscribe_events(thread_id, replay_history=False):
                run1_events.append(ev)
                if ev.type == EventType.DONE:
                    break

        watcher1 = asyncio.create_task(_watch_run1())
        await asyncio.sleep(0.02)

        await runtime.submit_run(thread_id, "帮我规划一个方案设计", user_id="alice")
        await asyncio.wait_for(watcher1, timeout=15.0)

        clarif_events_run1 = [e for e in run1_events if e.type == EventType.CLARIFICATION_REQUIRED]
        assert len(clarif_events_run1) == 1
        assert "question" in clarif_events_run1[0].data
        assert len(clarif_events_run1[0].data["options"]) >= 2

        done_run1 = [e for e in run1_events if e.type == EventType.DONE]
        assert done_run1[-1].data["status"] == "interrupted"

        thread_rec = await runtime.thread_store.get_thread(thread_id)
        assert thread_rec is not None
        assert thread_rec.status == "interrupted"

        snap_paused = await runtime.get_thread_snapshot(thread_id)
        assert snap_paused["pending_clarification"] is not None
        assert snap_paused["pending_clarification"]["question"] == clarif_events_run1[0].data["question"]

        # Now resume with user's answer and verify NO duplicate CLARIFICATION_REQUIRED or TOOL_START!
        run2_events: list[AgentEvent] = []

        async def _watch_run2() -> None:
            async for ev in bus.subscribe_events(thread_id, replay_history=False):
                run2_events.append(ev)
                if ev.type == EventType.DONE:
                    break

        watcher2 = asyncio.create_task(_watch_run2())
        await asyncio.sleep(0.02)

        await runtime.submit_resume(
            thread_id,
            answer="深度架构调研报告（含对比表格）",
            user_id="alice",
        )
        await asyncio.wait_for(watcher2, timeout=15.0)

        clarif_events_run2 = [e for e in run2_events if e.type == EventType.CLARIFICATION_REQUIRED]
        assert len(clarif_events_run2) == 0

        # Duplicate TOOL_START for replayed ask_clarification must be suppressed on resume
        replayed_starts = [
            e
            for e in run2_events
            if e.type == EventType.TOOL_START and e.data.get("tool_name") == "ask_clarification"
        ]
        assert len(replayed_starts) == 0

        done_run2 = [e for e in run2_events if e.type == EventType.DONE]
        assert done_run2[-1].data["status"] == "completed"

        tokens_text = "".join(
            str(e.data.get("token", "")) for e in run2_events if e.type == EventType.TOKEN
        )
        assert "深度架构调研报告" in tokens_text

        thread_rec_after = await runtime.thread_store.get_thread(thread_id)
        assert thread_rec_after is not None
        assert thread_rec_after.status == "idle"

        snap_final = await runtime.get_thread_snapshot(thread_id)
        assert snap_final["pending_clarification"] is None

        # Total CLARIFICATION_REQUIRED across entire thread history is strictly 1
        all_history = await bus.get_recent_events(thread_id)
        total_clarif = [e for e in all_history if e.type == EventType.CLARIFICATION_REQUIRED]
        assert len(total_clarif) == 1
    finally:
        await runtime.stop()


# ---------------------------------------------------------------------------
# 6. Full EngineRuntime Embedded Run (Planning + Skills + Subagents + Sandbox + Memory)
# ---------------------------------------------------------------------------


async def test_engine_runtime_full_research_workflow_with_mock_llm(tmp_path: Path) -> None:
    settings = _make_runtime_settings(tmp_path)
    bus = InMemoryEventBus()
    runtime = EngineRuntime(settings, bus=bus)
    await runtime.start(start_worker=True)
    try:
        # Seed a long-term memory so MemoryInjectionMiddleware injects it
        await runtime.memory_store.upsert_memory(
            MemoryItem(
                user_id="bob",
                category="profile",
                key="role",
                content="AI Platform Engineer working with Python and LangGraph.",
                confidence=0.95,
            )
        )

        thread_id = "thread_research_e2e"
        await runtime.thread_store.create_thread(thread_id, user_id="bob", title="New Session")

        events: list[AgentEvent] = []

        async def _watch() -> None:
            async for ev in bus.subscribe_events(thread_id, replay_history=False):
                events.append(ev)
                if ev.type == EventType.DONE:
                    break

        watcher = asyncio.create_task(_watch())
        await asyncio.sleep(0.02)

        await runtime.submit_run(
            thread_id,
            "请调研并分析 Python LangGraph 多智能体架构报告",
            user_id="bob",
        )
        await asyncio.wait_for(watcher, timeout=20.0)

        event_types = {e.type for e in events}
        assert EventType.RUN_STARTED in event_types
        assert EventType.PLAN_UPDATE in event_types
        assert EventType.SUBAGENT_UPDATE in event_types
        assert EventType.ARTIFACT_CREATED in event_types
        assert EventType.TOKEN in event_types
        assert EventType.DONE in event_types

        # Verify deterministic ordering: ARTIFACT_CREATED arrives BEFORE Lead write_file TOOL_END & DONE
        artifact_idx = next(i for i, e in enumerate(events) if e.type == EventType.ARTIFACT_CREATED)
        write_end_idx = next(
            i
            for i, e in enumerate(events)
            if e.type == EventType.TOOL_END
            and e.data.get("tool_name") == "write_file"
            and e.data.get("subagent_id") is None
        )
        done_idx = len(events) - 1
        assert artifact_idx < write_end_idx < done_idx

        done_ev = events[-1]
        assert done_ev.type == EventType.DONE
        assert done_ev.data["status"] == "completed"

        # Auto-titling should have replaced "New Session"
        thread_rec = await runtime.thread_store.get_thread(thread_id)
        assert thread_rec is not None
        assert thread_rec.title != "New Session"

        # Verify sandbox artifact persisted cleanly
        report = runtime.sandbox.read_file(thread_id, "/mnt/outputs/research_report.md")
        assert "AgentFlow 深度协作分析报告" in report

        # Verify snapshot reflects messages, plan, and artifacts
        snap = await runtime.get_thread_snapshot(thread_id)
        assert len(snap["plan"]) == 3
        assert "/mnt/outputs/research_report.md" in snap["artifacts"]
        assert any(m["role"] == "assistant" for m in snap["messages"])

        # Flush debounced async memory extraction and verify persistence
        extracted = await runtime.memory_extractor.flush(timeout=5.0)
        assert len(extracted) >= 1
    finally:
        await runtime.stop()


# ---------------------------------------------------------------------------
# 7. Regression Tests for Review Findings (M3, M6, M7)
# ---------------------------------------------------------------------------


async def test_multi_turn_start_run_resets_loop_history(tmp_path: Path) -> None:
    settings = _make_runtime_settings(tmp_path)
    bus = InMemoryEventBus()
    runtime = EngineRuntime(settings, bus=bus)
    await runtime.start(start_worker=True)
    try:
        thread_id = "thread_loop_reset"
        await runtime.thread_store.create_thread(thread_id, user_id="tester")

        # Turn 1: trigger loop detection so loop_history fills up & circuit-breaks
        events1: list[AgentEvent] = []

        async def _watch1() -> None:
            async for ev in bus.subscribe_events(thread_id, replay_history=False):
                events1.append(ev)
                if ev.type == EventType.DONE:
                    break

        w1 = asyncio.create_task(_watch1())
        await asyncio.sleep(0.02)
        await runtime.submit_run(thread_id, "trigger_loop", user_id="tester")
        await asyncio.wait_for(w1, timeout=15.0)

        mw1 = [
            e.data.get("action")
            for e in events1
            if e.type == EventType.MIDDLEWARE_EVENT and e.data.get("middleware") == "loop_detection"
        ]
        assert "loop_warning" in mw1
        assert "circuit_breaker_triggered" in mw1

        # Turn 2: fresh START_RUN must reset loop_history so a normal turn runs cleanly
        # and even a fresh loop starts from count=1 (warning before circuit breaker)
        events2: list[AgentEvent] = []

        async def _watch2() -> None:
            async for ev in bus.subscribe_events(thread_id, replay_history=False):
                events2.append(ev)
                if ev.type == EventType.DONE:
                    break

        w2 = asyncio.create_task(_watch2())
        await asyncio.sleep(0.02)
        await runtime.submit_run(thread_id, "你好，介绍一下你自己", user_id="tester")
        await asyncio.wait_for(w2, timeout=15.0)

        assert events2[-1].type == EventType.DONE
        assert events2[-1].data["status"] == "completed"

        # Inspect persisted loop_history on checkpoint: empty after turn 2's START_RUN reset
        assert runtime._snapshot_graph is not None
        snap = await runtime._snapshot_graph.aget_state({"configurable": {"thread_id": thread_id}})
        assert snap.values.get("loop_history") == []
    finally:
        await runtime.stop()


async def test_engine_runtime_cancel_run_cancels_active_and_queued_runs(tmp_path: Path) -> None:
    settings = _make_runtime_settings(tmp_path)
    bus = InMemoryEventBus()
    runtime = EngineRuntime(settings, bus=bus)
    await runtime.start(start_worker=True)
    try:
        thread_id = "thread_cancel_queued"
        await runtime.thread_store.create_thread(thread_id, user_id="canceller")

        started_gate = asyncio.Event()

        class _SlowStreamMock(MockDemoChatModel):
            async def _astream(self, messages: list[BaseMessage], **kwargs: Any):  # type: ignore[override]
                started_gate.set()
                await asyncio.sleep(5.0)
                async for chunk in super()._astream(messages, **kwargs):
                    yield chunk

        done_events: list[AgentEvent] = []

        async def _watch_two_dones() -> None:
            async for ev in bus.subscribe_events(thread_id, replay_history=False):
                if ev.type == EventType.DONE:
                    done_events.append(ev)
                    if len(done_events) >= 2:
                        break

        watcher = asyncio.create_task(_watch_two_dones())
        await asyncio.sleep(0.02)

        with patch("agentflow.engine.runner.create_chat_model", return_value=_SlowStreamMock()):
            await runtime.submit_run(thread_id, "first slow run", user_id="canceller")
            await asyncio.wait_for(started_gate.wait(), timeout=5.0)
            # Queue a second run on the same thread while the first is still running
            await runtime.submit_run(thread_id, "second queued run", user_id="canceller")
            await asyncio.sleep(0.05)

            cancelled = await runtime.cancel_run(thread_id)
            assert cancelled is True
            await asyncio.wait_for(watcher, timeout=5.0)

        assert len(done_events) == 2
        assert all(ev.data.get("status") == "cancelled" for ev in done_events)
    finally:
        await runtime.stop()


async def test_model_profile_persisted_on_resume_and_propagated_to_subagents(
    tmp_path: Path,
) -> None:
    settings = _make_runtime_settings(tmp_path)
    # Add a custom mock profile so create_chat_model accepts it cleanly without API keys
    settings.models.profiles["custom_mock"] = ModelProfile(
        provider="mock",
        model="agentflow-custom-mock-v1",
        temperature=0.0,
    )

    bus = InMemoryEventBus()
    runtime = EngineRuntime(settings, bus=bus)
    await runtime.start(start_worker=True)
    try:
        # Part A: Verify model_profile is persisted across interrupt -> resume
        thread_clarify = "thread_profile_resume"
        await runtime.thread_store.create_thread(thread_clarify, user_id="alice")

        observed_lead_profiles: list[str | None] = []
        original_create = __import__(
            "agentflow.models.factory", fromlist=["create_chat_model"]
        ).create_chat_model

        def _spy_create_chat_model(cfg: AgentFlowSettings, **kwargs: Any) -> Any:
            if kwargs.get("role") == "lead":
                observed_lead_profiles.append(kwargs.get("profile_override"))
            return original_create(cfg, **kwargs)

        with patch("agentflow.engine.runner.create_chat_model", side_effect=_spy_create_chat_model):
            w1_done = asyncio.Event()

            async def _w1() -> None:
                async for ev in bus.subscribe_events(thread_clarify, replay_history=False):
                    if ev.type == EventType.DONE:
                        w1_done.set()
                        break

            t1 = asyncio.create_task(_w1())
            await asyncio.sleep(0.02)
            await runtime.submit_run(
                thread_clarify,
                "帮我规划方案设计",
                user_id="alice",
                model_profile="custom_mock",
            )
            await asyncio.wait_for(w1_done.wait(), timeout=15.0)
            await t1

            w2_done = asyncio.Event()

            async def _w2() -> None:
                async for ev in bus.subscribe_events(thread_clarify, replay_history=False):
                    if ev.type == EventType.DONE:
                        w2_done.set()
                        break

            t2 = asyncio.create_task(_w2())
            await asyncio.sleep(0.02)
            # Resume WITHOUT passing model_profile: must restore persisted "custom_mock"!
            await runtime.submit_resume(
                thread_clarify,
                answer="快速精简要点总结",
                user_id="alice",
            )
            await asyncio.wait_for(w2_done.wait(), timeout=15.0)
            await t2

        assert observed_lead_profiles == ["custom_mock", "custom_mock"]

        # Part B: Verify model_profile propagates into SubagentManager.dispatch_batch
        thread_sub = "thread_profile_subagents"
        await runtime.thread_store.create_thread(thread_sub, user_id="alice")
        observed_sub_profiles: list[str | None] = []
        orig_dispatch = runtime.subagent_manager.dispatch_batch

        def _spy_dispatch(*args: Any, **kwargs: Any) -> Any:
            observed_sub_profiles.append(kwargs.get("model_profile"))
            return orig_dispatch(*args, **kwargs)

        with patch.object(runtime.subagent_manager, "dispatch_batch", side_effect=_spy_dispatch):
            w3_done = asyncio.Event()

            async def _w3() -> None:
                async for ev in bus.subscribe_events(thread_sub, replay_history=False):
                    if ev.type == EventType.DONE:
                        w3_done.set()
                        break

            t3 = asyncio.create_task(_w3())
            await asyncio.sleep(0.02)
            await runtime.submit_run(
                thread_sub,
                "请调研并分析架构报告",
                user_id="alice",
                model_profile="custom_mock",
            )
            await asyncio.wait_for(w3_done.wait(), timeout=20.0)
            await t3

        assert observed_sub_profiles == ["custom_mock"]
    finally:
        await runtime.stop()
