"""Unit tests for SubagentManager concurrency, semaphore cap, timeouts, cancellation, and events."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool
from pydantic import ConfigDict, Field, ValidationError

from agentflow.config.settings import AgentFlowSettings
from agentflow.engine.subagents import (
    SubagentManager,
    SubagentProfile,
    SubagentStatus,
    SubagentTaskSpec,
    build_subagent_tool,
    filter_tools_for_profile,
    get_subagent_profile,
)
from agentflow.events import EventType
from agentflow.models.mock_llm import MockDemoChatModel


class _ConcurrencyTracker:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0


class _TrackingSleepChatModel(BaseChatModel):
    """Deterministic thread-safe ChatModel that sleeps to test parallelism & concurrency caps."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    sleep_seconds: float = 0.15
    tracker: _ConcurrencyTracker | None = Field(default=None)

    @property
    def _llm_type(self) -> str:
        return "tracking-sleep-mock"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.tracker is not None:
            with self.tracker.lock:
                self.tracker.active += 1
                self.tracker.peak = max(self.tracker.peak, self.tracker.active)
        try:
            time.sleep(self.sleep_seconds)
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="subagent-done"))]
            )
        finally:
            if self.tracker is not None:
                with self.tracker.lock:
                    self.tracker.active -= 1


def test_subagent_profile_blocks_forbidden_tools_and_supports_mcp_wildcard() -> None:
    with pytest.raises(ValidationError):
        SubagentProfile(
            name="bad",
            description="bad",
            system_prompt="bad",
            allowed_tools=["read_file", "dispatch_subagents"],
        )

    with pytest.raises(ValidationError):
        SubagentProfile(
            name="bad2",
            description="bad2",
            system_prompt="bad2",
            allowed_tools=["ask_clarification"],
        )

    researcher = get_subagent_profile("researcher")
    analyst = get_subagent_profile("analyst")
    dummy_tools = [
        StructuredTool.from_function(func=lambda: "ok", name="web_search", description="search"),
        StructuredTool.from_function(
            func=lambda: "ok", name="mcp__demo__calculator", description="mcp calc"
        ),
        StructuredTool.from_function(
            func=lambda: "no", name="dispatch_subagents", description="forbidden"
        ),
        StructuredTool.from_function(
            func=lambda: "no", name="ask_clarification", description="forbidden"
        ),
    ]
    assert [t.name for t in filter_tools_for_profile(researcher, dummy_tools)] == ["web_search"]
    assert [t.name for t in filter_tools_for_profile(analyst, dummy_tools)] == [
        "mcp__demo__calculator"
    ]


def test_subagent_manager_parallel_execution_speedup() -> None:
    settings = AgentFlowSettings()
    sleep_s = 0.18
    tracker = _ConcurrencyTracker()
    manager = SubagentManager(
        settings,
        model_factory=lambda: _TrackingSleepChatModel(sleep_seconds=sleep_s, tracker=tracker),
        max_concurrency=3,
        default_timeout_seconds=5.0,
    )
    try:
        tasks = [
            SubagentTaskSpec(profile="researcher", title=f"Task {i}", instruction=f"Do {i}")
            for i in range(3)
        ]
        t0 = time.monotonic()
        records = manager.dispatch_batch(
            thread_id="t_parallel",
            run_id="r_parallel",
            tasks=tasks,
        )
        elapsed = time.monotonic() - t0

        assert len(records) == 3
        assert all(r.status == SubagentStatus.COMPLETED for r in records)
        assert all(r.summary == "subagent-done" for r in records)
        # Sequential would take >= 3 * 0.18 = 0.54s; parallel with 3 slots should finish much faster
        assert elapsed < sleep_s * 2.4
        assert tracker.peak >= 2
    finally:
        manager.shutdown(wait=True)


def test_subagent_manager_semaphore_enforces_max_concurrency() -> None:
    settings = AgentFlowSettings()
    tracker = _ConcurrencyTracker()
    manager = SubagentManager(
        settings,
        model_factory=lambda: _TrackingSleepChatModel(sleep_seconds=0.14, tracker=tracker),
        max_concurrency=2,
        default_timeout_seconds=5.0,
    )
    try:
        tasks = [
            SubagentTaskSpec(profile="general", title=f"Job {i}", instruction=f"Run job {i}")
            for i in range(4)
        ]
        records = manager.dispatch_batch(
            thread_id="t_sem",
            run_id="r_sem",
            tasks=tasks,
        )

        assert len(records) == 4
        assert all(r.status == SubagentStatus.COMPLETED for r in records)
        assert tracker.peak <= 2
        assert tracker.peak == 2
        assert tracker.active == 0
        assert len(manager.get_records("t_sem")) == 4

        manager.clear_thread("t_sem")
        assert manager.get_records("t_sem") == []
    finally:
        manager.shutdown(wait=True)


def test_subagent_manager_timeout_releases_semaphore_permit_for_immediate_next_batch() -> None:
    settings = AgentFlowSettings()
    use_fast = threading.Event()

    def _model_factory() -> BaseChatModel:
        if use_fast.is_set():
            return _TrackingSleepChatModel(sleep_seconds=0.05)
        return _TrackingSleepChatModel(sleep_seconds=1.5)

    # max_concurrency=1 strictly tests whether permit reclamation works after a blocking timeout!
    manager = SubagentManager(
        settings,
        model_factory=_model_factory,
        max_concurrency=1,
        default_timeout_seconds=5.0,
    )
    try:
        slow_tasks = [
            SubagentTaskSpec(
                profile="analyst",
                title="Slow Blocking Task",
                instruction="Take too long",
                timeout_seconds=0.15,
            )
        ]
        t0 = time.monotonic()
        records1 = manager.dispatch_batch(
            thread_id="t_timeout",
            run_id="r_timeout_1",
            tasks=slow_tasks,
        )
        elapsed1 = time.monotonic() - t0

        assert len(records1) == 1
        assert records1[0].status == SubagentStatus.TIMED_OUT
        assert records1[0].error is not None
        assert "timed out" in records1[0].error.lower()
        assert elapsed1 < 0.7

        # Immediately submit a second batch while the first worker thread is still winding down.
        # Because the semaphore permit was reclaimed on timeout, this must NOT wait 1.5s!
        use_fast.set()
        t1 = time.monotonic()
        records2 = manager.dispatch_batch(
            thread_id="t_timeout",
            run_id="r_timeout_2",
            tasks=[
                SubagentTaskSpec(
                    profile="general",
                    title="Fast Follow-up Task",
                    instruction="Complete quickly",
                    timeout_seconds=2.0,
                )
            ],
        )
        elapsed2 = time.monotonic() - t1

        assert len(records2) == 1
        assert records2[0].status == SubagentStatus.COMPLETED
        assert elapsed2 < 0.6
    finally:
        manager.shutdown(wait=False)


def test_subagent_manager_cancel_thread_transitions_to_cancelled() -> None:
    settings = AgentFlowSettings()
    manager = SubagentManager(
        settings,
        model_factory=lambda: _TrackingSleepChatModel(sleep_seconds=1.5),
        max_concurrency=1,
        default_timeout_seconds=10.0,
    )
    try:
        tasks = [
            SubagentTaskSpec(profile="researcher", title="Task A", instruction="Long work A"),
            SubagentTaskSpec(profile="analyst", title="Task B", instruction="Long work B"),
        ]

        def _cancel_soon() -> None:
            time.sleep(0.12)
            manager.cancel_thread("t_cancel")

        canceller = threading.Thread(target=_cancel_soon, daemon=True)
        canceller.start()

        t0 = time.monotonic()
        records = manager.dispatch_batch(
            thread_id="t_cancel",
            run_id="r_cancel",
            tasks=tasks,
        )
        elapsed = time.monotonic() - t0
        canceller.join(timeout=1.0)

        assert len(records) == 2
        assert all(r.status == SubagentStatus.CANCELLED for r in records)
        assert elapsed < 0.9
    finally:
        manager.shutdown(wait=False)


async def test_subagent_manager_emits_live_subagent_update_events_and_tool_works() -> None:
    settings = AgentFlowSettings()
    manager = SubagentManager(
        settings,
        model_factory=MockDemoChatModel,
        max_concurrency=2,
        default_timeout_seconds=10.0,
    )
    events: list[tuple[EventType, dict[str, Any]]] = []

    async def _emit(event_type: EventType, data: dict[str, Any]) -> None:
        events.append((event_type, data))

    try:
        tool = build_subagent_tool(
            manager,
            thread_id="t_live_events",
            run_id="r_live_events",
            emit_event=_emit,
        )
        output = await tool.ainvoke(
            {
                "tasks": [
                    {
                        "profile": "researcher",
                        "title": "Architecture survey",
                        "instruction": "Investigate LangGraph SSE architecture",
                    },
                    {
                        "profile": "analyst",
                        "title": "Metrics check",
                        "instruction": "Analyze latency metrics",
                    },
                ]
            }
        )

        assert "completed" in output
        sub_updates = [data for ev_type, data in events if ev_type == EventType.SUBAGENT_UPDATE]
        statuses_seen = {item["status"] for item in sub_updates}
        assert "pending" in statuses_seen
        assert "running" in statuses_seen
        assert "completed" in statuses_seen

        records = manager.get_records("t_live_events")
        assert len(records) == 2
        assert all(r.status == SubagentStatus.COMPLETED for r in records)
    finally:
        manager.shutdown(wait=True)
