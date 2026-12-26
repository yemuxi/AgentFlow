"""ThreadPoolExecutor + Semaphore concurrent subagent scheduler and lifecycle manager."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import uuid4

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from agentflow.config.settings import AgentFlowSettings
from agentflow.engine.budget import RunBudget, current_budget
from agentflow.engine.subagents.profiles import (
    FORBIDDEN_SUBAGENT_TOOLS,
    SubagentProfile,
    filter_tools_for_profile,
    get_subagent_profile,
)
from agentflow.events import EventType
from agentflow.models.factory import create_chat_model

logger = logging.getLogger(__name__)

SubagentEmitFn = Callable[[EventType, dict[str, Any]], Awaitable[None]]
ToolsFactoryFn = Callable[[SubagentProfile], Sequence[BaseTool]]

_TOOL_ERROR_PREFIXES: tuple[str, ...] = (
    "Error:",
    "MCP Tool Error",
    "Search error",
    "Fetch error",
    "Blocked by SSRF policy:",
)


def _is_tool_error_output(output: str) -> bool:
    stripped = output.lstrip()
    return any(stripped.startswith(prefix) for prefix in _TOOL_ERROR_PREFIXES)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class SubagentStatus(str, Enum):
    """Lifecycle status of an individual subagent execution."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


_TERMINAL_STATUSES: frozenset[SubagentStatus] = frozenset(
    {
        SubagentStatus.COMPLETED,
        SubagentStatus.FAILED,
        SubagentStatus.TIMED_OUT,
        SubagentStatus.CANCELLED,
    }
)


class SubagentTaskSpec(BaseModel):
    """Specification for one delegated subagent subtask."""

    profile: str = Field(
        default="general",
        description="Subagent profile name: 'researcher', 'analyst', or 'general'.",
    )
    title: str = Field(description="Short human-readable title describing the subtask.")
    instruction: str = Field(description="Detailed instructions and deliverables for the subagent.")
    timeout_seconds: float | None = Field(
        default=None,
        gt=0,
        description="Optional per-task timeout override in seconds.",
    )


class SubagentRecord(BaseModel):
    """Observable execution record for a dispatched subagent."""

    subagent_id: str = Field(default_factory=lambda: f"sub_{uuid4().hex[:10]}")
    thread_id: str
    run_id: str
    profile: str
    title: str
    status: SubagentStatus = SubagentStatus.PENDING
    created_at: str = Field(default_factory=_utc_now_iso)
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    summary: str = ""
    error: str | None = None


@dataclass
class _ManagedTask:
    spec: SubagentTaskSpec
    profile: SubagentProfile
    record: SubagentRecord
    timeout_seconds: float
    model_profile: str | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    submitted_monotonic: float = field(default_factory=time.monotonic)
    started_monotonic: float | None = None
    budget: RunBudget | None = None
    permit_held: bool = False
    future: Future[None] | None = None


def _emit_threadsafe(
    emit_event: SubagentEmitFn | None,
    loop: asyncio.AbstractEventLoop | None,
    event_type: EventType,
    data: dict[str, Any],
) -> None:
    """Safely bridge an async event callback from a worker thread to the main asyncio loop."""
    if emit_event is None or loop is None or loop.is_closed() or not loop.is_running():
        return
    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None

    if running_loop is loop:
        loop.create_task(emit_event(event_type, data))
        return

    try:
        future = asyncio.run_coroutine_threadsafe(emit_event(event_type, data), loop)
        future.result(timeout=2.0)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Subagent event emission failed (%s): %s", event_type.value, exc)


def _extract_tool_call(tc: Any) -> tuple[str, dict[str, Any], str]:
    if isinstance(tc, dict):
        name = str(tc.get("name") or "")
        args = tc.get("args")
        tc_id = str(tc.get("id") or f"call_{uuid4().hex[:8]}")
        return name, dict(args) if isinstance(args, dict) else {}, tc_id
    name = str(getattr(tc, "name", "") or "")
    args = getattr(tc, "args", None)
    tc_id = str(getattr(tc, "id", "") or f"call_{uuid4().hex[:8]}")
    return name, dict(args) if isinstance(args, dict) else {}, tc_id


class SubagentManager:
    """Concurrent subagent scheduler backed by `ThreadPoolExecutor` + `threading.Semaphore`.

    Enforces global max concurrency, per-task timeouts with immediate permit reclamation,
    cooperative cancellation, isolated mini-ReAct execution loops, and thread-safe live
    SSE event bridging.
    """

    def __init__(
        self,
        settings: AgentFlowSettings,
        *,
        model_factory: Callable[[], BaseChatModel] | None = None,
        max_concurrency: int | None = None,
        default_timeout_seconds: float | None = None,
        max_steps_per_subagent: int | None = None,
    ) -> None:
        self.settings = settings
        self.max_concurrency = max(
            1,
            int(
                max_concurrency
                if max_concurrency is not None
                else settings.subagents.max_concurrency
            ),
        )
        self.default_timeout_seconds = float(
            default_timeout_seconds
            if default_timeout_seconds is not None
            else settings.subagents.default_timeout_seconds
        )
        self.max_steps_per_subagent = max(
            1,
            int(
                max_steps_per_subagent
                if max_steps_per_subagent is not None
                else settings.subagents.max_steps_per_subagent
            ),
        )
        self._model_factory = model_factory
        self._semaphore = threading.Semaphore(self.max_concurrency)
        # Keep modest headroom over max_concurrency so timed-out threads winding down
        # do not starve newly eligible work once semaphore permits are reclaimed.
        pool_workers = max(self.max_concurrency * 2, self.max_concurrency + 2)
        self._executor = ThreadPoolExecutor(
            max_workers=pool_workers,
            thread_name_prefix="agentflow-subagent",
        )
        self._lock = threading.RLock()
        self._records: dict[str, list[SubagentRecord]] = defaultdict(list)
        self._thread_cancel_events: dict[str, set[threading.Event]] = defaultdict(set)
        self._shutdown = False

    def _create_subagent_model(self, model_profile: str | None = None) -> BaseChatModel:
        if self._model_factory is not None:
            return self._model_factory()
        return create_chat_model(
            self.settings,
            role="subagent",
            profile_override=model_profile,
            streaming=False,
        )

    def _record_payload(self, record: SubagentRecord) -> dict[str, Any]:
        return record.model_dump(mode="json")

    def _release_permit_once(self, managed: _ManagedTask) -> None:
        """Atomically release a task's semaphore permit at most once."""
        with self._lock:
            if not managed.permit_held:
                return
            managed.permit_held = False
        self._semaphore.release()

    def _is_cancelled(
        self,
        managed: _ManagedTask,
        batch_cancel: threading.Event,
        external_cancel: threading.Event | None,
    ) -> bool:
        return (
            managed.cancel_event.is_set()
            or batch_cancel.is_set()
            or (external_cancel is not None and external_cancel.is_set())
        )

    def _finalize_record(
        self,
        managed: _ManagedTask,
        status: SubagentStatus,
        *,
        summary: str | None = None,
        error: str | None = None,
        emit_event: SubagentEmitFn | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> bool:
        """Atomically transition a record to a terminal state if not already finalized."""
        with self._lock:
            if managed.record.status in _TERMINAL_STATUSES:
                return False
            now_iso = _utc_now_iso()
            managed.record.status = status
            managed.record.finished_at = now_iso
            base_mono = (
                managed.started_monotonic
                if managed.started_monotonic is not None
                else managed.submitted_monotonic
            )
            managed.record.duration_ms = max(0, int((time.monotonic() - base_mono) * 1000))
            if summary is not None:
                managed.record.summary = summary
            if error is not None:
                managed.record.error = error
            snapshot = self._record_payload(managed.record)

        _emit_threadsafe(emit_event, loop, EventType.SUBAGENT_UPDATE, snapshot)
        return True

    def _run_subagent_worker(
        self,
        managed: _ManagedTask,
        tools_factory: ToolsFactoryFn | None,
        emit_event: SubagentEmitFn | None,
        loop: asyncio.AbstractEventLoop | None,
        batch_cancel: threading.Event,
        external_cancel: threading.Event | None,
    ) -> None:
        # Acquire concurrency permit cooperatively so cancelled/timed-out pending tasks exit fast
        try:
            while True:
                if self._is_cancelled(managed, batch_cancel, external_cancel):
                    with self._lock:
                        already_terminal = managed.record.status in _TERMINAL_STATUSES
                    if not already_terminal:
                        self._finalize_record(
                            managed,
                            SubagentStatus.CANCELLED,
                            error="Cancelled before starting",
                            emit_event=emit_event,
                            loop=loop,
                        )
                    return

                if self._semaphore.acquire(timeout=0.05):
                    with self._lock:
                        if managed.record.status in _TERMINAL_STATUSES:
                            self._semaphore.release()
                            return
                        managed.permit_held = True
                    break

            with self._lock:
                if managed.record.status in _TERMINAL_STATUSES:
                    return
                if self._is_cancelled(managed, batch_cancel, external_cancel):
                    should_cancel = True
                else:
                    should_cancel = False
                    managed.record.status = SubagentStatus.RUNNING
                    managed.record.started_at = _utc_now_iso()
                    managed.started_monotonic = time.monotonic()
                    running_payload = self._record_payload(managed.record)

            if should_cancel:
                self._finalize_record(
                    managed,
                    SubagentStatus.CANCELLED,
                    error="Cancelled before execution",
                    emit_event=emit_event,
                    loop=loop,
                )
                return

            _emit_threadsafe(emit_event, loop, EventType.SUBAGENT_UPDATE, running_payload)

            summary = self._execute_react_loop(
                managed=managed,
                tools_factory=tools_factory,
                emit_event=emit_event,
                loop=loop,
                batch_cancel=batch_cancel,
                external_cancel=external_cancel,
            )

            if self._is_cancelled(managed, batch_cancel, external_cancel):
                self._finalize_record(
                    managed,
                    SubagentStatus.CANCELLED,
                    error="Cancelled during execution",
                    emit_event=emit_event,
                    loop=loop,
                )
                return

            self._finalize_record(
                managed,
                SubagentStatus.COMPLETED,
                summary=summary,
                emit_event=emit_event,
                loop=loop,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Subagent '%s' (%s) failed: %s",
                managed.record.subagent_id,
                managed.record.profile,
                exc,
            )
            self._finalize_record(
                managed,
                SubagentStatus.FAILED,
                error=str(exc),
                emit_event=emit_event,
                loop=loop,
            )
        finally:
            self._release_permit_once(managed)

    def _execute_react_loop(
        self,
        *,
        managed: _ManagedTask,
        tools_factory: ToolsFactoryFn | None,
        emit_event: SubagentEmitFn | None,
        loop: asyncio.AbstractEventLoop | None,
        batch_cancel: threading.Event,
        external_cancel: threading.Event | None,
    ) -> str:
        profile = managed.profile
        raw_tools = list(tools_factory(profile)) if tools_factory is not None else []
        allowed_tools = filter_tools_for_profile(profile, raw_tools)
        # Extra defense-in-depth against fork bombs or nested interrupts
        tools_by_name = {
            t.name: t for t in allowed_tools if t.name not in FORBIDDEN_SUBAGENT_TOOLS
        }

        model = self._create_subagent_model(model_profile=managed.model_profile)
        bound_model: Any = (
            model.bind_tools(list(tools_by_name.values())) if tools_by_name else model
        )

        system_prompt = (
            f"Subagent Profile: {profile.name}\n"
            f"Subagent Role: {profile.description}\n\n"
            f"{profile.system_prompt}"
        )
        messages: list[BaseMessage] = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"Task: {managed.spec.title}\n\n{managed.spec.instruction}"),
        ]

        max_steps = min(profile.max_steps, self.max_steps_per_subagent)
        final_text = ""

        for _step in range(max_steps):
            if self._is_cancelled(managed, batch_cancel, external_cancel):
                return final_text

            if (
                managed.started_monotonic is not None
                and (time.monotonic() - managed.started_monotonic) >= managed.timeout_seconds
            ):
                self._finalize_record(
                    managed,
                    SubagentStatus.TIMED_OUT,
                    error=f"Timed out after {managed.timeout_seconds}s",
                    emit_event=emit_event,
                    loop=loop,
                )
                managed.cancel_event.set()
                self._release_permit_once(managed)
                return final_text

            model_name = str(getattr(model, "model_name", None) or managed.model_profile or "unknown")
            if managed.budget:
                managed.budget.before_model(model_name)
            response = bound_model.invoke(messages)
            if managed.budget:
                _emit_threadsafe(
                    emit_event, loop, EventType.MIDDLEWARE_EVENT,
                    managed.budget.usage(model_name, response, managed.record.subagent_id),
                )
            if not isinstance(response, AIMessage):
                response = AIMessage(content=str(getattr(response, "content", response)))
            messages.append(response)

            if response.content:
                final_text = str(response.content)

            if not response.tool_calls:
                break

            for tc in response.tool_calls:
                if self._is_cancelled(managed, batch_cancel, external_cancel):
                    return final_text

                if managed.budget:
                    managed.budget.before_tool()
                tc_name, tc_args, tc_id = _extract_tool_call(tc)
                _emit_threadsafe(
                    emit_event,
                    loop,
                    EventType.TOOL_START,
                    {
                        "tool_name": tc_name,
                        "tool_args": tc_args,
                        "tool_call_id": tc_id,
                        "subagent_id": managed.record.subagent_id,
                        "profile": profile.name,
                    },
                )

                tool_obj = tools_by_name.get(tc_name)
                tool_error: str | None = None
                if tool_obj is None:
                    tool_output = (
                        f"Error: Tool '{tc_name}' is not available to subagent profile '{profile.name}'."
                    )
                    tool_error = tool_output
                else:
                    try:
                        raw_out = tool_obj.invoke(tc_args)
                        tool_output = str(raw_out)
                        if _is_tool_error_output(tool_output):
                            tool_error = tool_output
                    except Exception as exc:  # noqa: BLE001
                        tool_output = f"Error executing '{tc_name}': {exc}"
                        tool_error = str(exc)

                _emit_threadsafe(
                    emit_event,
                    loop,
                    EventType.TOOL_END,
                    {
                        "tool_name": tc_name,
                        "tool_call_id": tc_id,
                        "output_preview": tool_output[:500],
                        "error": tool_error,
                        "subagent_id": managed.record.subagent_id,
                        "profile": profile.name,
                    },
                )
                messages.append(
                    ToolMessage(
                        content=tool_output,
                        tool_call_id=tc_id,
                        name=tc_name,
                    )
                )

        return final_text or f"Subagent '{profile.name}' completed task '{managed.spec.title}'."

    def dispatch_batch(
        self,
        thread_id: str,
        run_id: str,
        tasks: Sequence[SubagentTaskSpec | dict[str, Any]],
        tools_factory: ToolsFactoryFn | None = None,
        emit_event: SubagentEmitFn | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
        cancel_event: threading.Event | None = None,
        *,
        model_profile: str | None = None,
    ) -> list[SubagentRecord]:
        """Dispatch a batch of subagent tasks concurrently and wait until all reach terminal states."""
        specs: list[SubagentTaskSpec] = [
            t if isinstance(t, SubagentTaskSpec) else SubagentTaskSpec.model_validate(t)
            for t in tasks
        ]
        if not specs:
            return []

        batch_cancel = threading.Event()
        managed_tasks: list[_ManagedTask] = []

        with self._lock:
            if self._shutdown:
                raise RuntimeError("SubagentManager has been shut down")
            self._thread_cancel_events[thread_id].add(batch_cancel)
            for spec in specs:
                profile = get_subagent_profile(spec.profile, fallback_general=True)
                timeout_s = float(
                    spec.timeout_seconds
                    if spec.timeout_seconds is not None
                    else self.default_timeout_seconds
                )
                record = SubagentRecord(
                    thread_id=thread_id,
                    run_id=run_id,
                    profile=profile.name,
                    title=spec.title,
                    status=SubagentStatus.PENDING,
                )
                managed = _ManagedTask(
                    spec=spec,
                    profile=profile,
                    record=record,
                    timeout_seconds=timeout_s,
                    budget=current_budget.get(),
                    model_profile=model_profile,
                )
                self._records[thread_id].append(record)
                managed_tasks.append(managed)

        try:
            for idx, managed in enumerate(managed_tasks):
                _emit_threadsafe(
                    emit_event,
                    loop,
                    EventType.SUBAGENT_UPDATE,
                    self._record_payload(managed.record),
                )
                try:
                    with self._lock:
                        if self._shutdown:
                            raise RuntimeError("SubagentManager shutting down")
                        managed.future = self._executor.submit(
                            self._run_subagent_worker,
                            managed,
                            tools_factory,
                            emit_event,
                            loop,
                            batch_cancel,
                            cancel_event,
                        )
                except RuntimeError as exc:
                    batch_cancel.set()
                    for unsubmitted in managed_tasks[idx:]:
                        unsubmitted.cancel_event.set()
                        self._finalize_record(
                            unsubmitted,
                            SubagentStatus.CANCELLED,
                            error=f"SubagentManager unavailable: {exc}",
                            emit_event=emit_event,
                            loop=loop,
                        )
                    break

            while True:
                all_done = True
                now_mono = time.monotonic()
                external_cancelled = batch_cancel.is_set() or (
                    cancel_event is not None and cancel_event.is_set()
                )

                for managed in managed_tasks:
                    with self._lock:
                        status = managed.record.status
                        started_mono = managed.started_monotonic

                    if status in _TERMINAL_STATUSES:
                        continue

                    if external_cancelled:
                        managed.cancel_event.set()
                        if managed.future is not None:
                            managed.future.cancel()
                        self._finalize_record(
                            managed,
                            SubagentStatus.CANCELLED,
                            error="Cancelled by thread cancellation request",
                            emit_event=emit_event,
                            loop=loop,
                        )
                        self._release_permit_once(managed)
                        continue

                    timed_out = False
                    if started_mono is not None:
                        if (now_mono - started_mono) >= managed.timeout_seconds:
                            timed_out = True
                    else:
                        # Guard against indefinite queue starvation if upstream tasks stall
                        pending_limit = max(managed.timeout_seconds * 2.0, managed.timeout_seconds + 5.0)
                        if (now_mono - managed.submitted_monotonic) >= pending_limit:
                            timed_out = True

                    if timed_out:
                        managed.cancel_event.set()
                        if managed.future is not None:
                            managed.future.cancel()
                        self._finalize_record(
                            managed,
                            SubagentStatus.TIMED_OUT,
                            error=f"Subagent timed out after {managed.timeout_seconds}s",
                            emit_event=emit_event,
                            loop=loop,
                        )
                        # Immediately reclaim semaphore permit so timed-out blocking workers
                        # cannot starve subsequent batches.
                        self._release_permit_once(managed)
                        continue

                    all_done = False

                if all_done:
                    break
                time.sleep(0.02)
        finally:
            with self._lock:
                events = self._thread_cancel_events.get(thread_id)
                if events is not None:
                    events.discard(batch_cancel)
                    if not events:
                        self._thread_cancel_events.pop(thread_id, None)

        with self._lock:
            return [m.record.model_copy(deep=True) for m in managed_tasks]

    def cancel_thread(self, thread_id: str) -> int:
        """Signal cooperative cancellation to all active subagent batches for `thread_id`."""
        with self._lock:
            events = list(self._thread_cancel_events.get(thread_id, ()))
            for ev in events:
                ev.set()
            return len(events)

    def clear_thread(self, thread_id: str) -> None:
        """Prune stored SubagentRecords for a deleted thread."""
        with self._lock:
            self._records.pop(thread_id, None)

    def get_records(self, thread_id: str) -> list[SubagentRecord]:
        """Return copies of all SubagentRecords recorded for `thread_id`."""
        with self._lock:
            return [rec.model_copy(deep=True) for rec in self._records.get(thread_id, ())]

    def shutdown(self, *, wait: bool = False) -> None:
        """Cancel active batches and shut down the backing ThreadPoolExecutor."""
        with self._lock:
            self._shutdown = True
            for events in self._thread_cancel_events.values():
                for ev in events:
                    ev.set()
        self._executor.shutdown(wait=wait, cancel_futures=True)
