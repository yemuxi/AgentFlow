"""EngineRuntime orchestrating LangGraph execution, EventBus worker, tools, and persistence."""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
import weakref
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from agentflow.bus.base import EventBus
from agentflow.bus.factory import create_event_bus
from agentflow.config.settings import AgentFlowSettings
from agentflow.engine.graph import build_lead_agent_graph
from agentflow.engine.middleware import (
    ClarificationMiddleware,
    ContextCompressionMiddleware,
    DanglingToolCallFixMiddleware,
    LoopDetectionMiddleware,
    MemoryInjectionMiddleware,
    MiddlewareChain,
    MiddlewareContext,
    SkillInjectionMiddleware,
    TaskPlanningMiddleware,
)
from agentflow.engine.subagents import (
    SubagentManager,
    SubagentProfile,
    build_subagent_tool,
    filter_tools_for_profile,
)
from agentflow.events import AgentEvent, EngineCommand, EngineCommandType, EventType
from agentflow.github import build_deep_tool
from agentflow.mcp.manager import MCPManager
from agentflow.memory.extractor import AsyncMemoryExtractor
from agentflow.models.factory import create_chat_model
from agentflow.observability import Trace
from agentflow.observability.store import TraceStore
from agentflow.persistence.checkpointer import CheckpointerManager
from agentflow.persistence.memory_store import MemoryItem, MemoryStore
from agentflow.persistence.thread_store import ThreadStore
from agentflow.rag import build_search_tool
from agentflow.sandbox.base import SandboxProvider
from agentflow.sandbox.factory import create_sandbox
from agentflow.sandbox.tools import build_sandbox_tools
from agentflow.skills.registry import SkillMetadata, SkillsRegistry
from agentflow.tools.clarification import build_clarification_tool
from agentflow.tools.github import github_repository
from agentflow.tools.planning import build_planning_tool
from agentflow.tools.search import build_search_tools

logger = logging.getLogger(__name__)

_DEFAULT_THREAD_TITLES: frozenset[str] = frozenset({"New Conversation", "New Session"})


@dataclass(eq=False)
class _ActiveRun:
    run_id: str
    task: asyncio.Task[None]
    cancel_event: threading.Event


def _extract_interrupt_payload(state_snapshot: Any) -> dict[str, Any] | None:
    """Inspect a LangGraph StateSnapshot and return the first pending interrupt payload, if any."""
    if state_snapshot is None:
        return None

    interrupt_objs: list[Any] = []
    tasks = getattr(state_snapshot, "tasks", None) or ()
    for task in tasks:
        task_interrupts = getattr(task, "interrupts", None) or ()
        interrupt_objs.extend(task_interrupts)

    if not interrupt_objs:
        top_interrupts = getattr(state_snapshot, "interrupts", None) or ()
        interrupt_objs.extend(top_interrupts)

    if not interrupt_objs:
        return None

    first = interrupt_objs[0]
    raw_value = getattr(first, "value", first)
    if isinstance(raw_value, dict):
        return {
            "question": str(raw_value.get("question") or "Please clarify your requirements."),
            "options": [str(opt) for opt in (raw_value.get("options") or [])],
            "run_id": raw_value.get("run_id"),
        }
    return {
        "question": str(raw_value),
        "options": [],
        "run_id": None,
    }


def _extract_content_text(content: Any) -> str:
    """Extract clean readable text from string or multimodal list message content."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
                else:
                    nested = block.get("content")
                    if isinstance(nested, str):
                        parts.append(nested)
        return "\n".join(p for p in parts if p)
    return str(content)


def _serialize_message(msg: BaseMessage) -> dict[str, Any]:
    """Serialize a LangChain BaseMessage into a frontend/API-friendly dictionary."""
    if isinstance(msg, HumanMessage):
        role = "user"
    elif isinstance(msg, AIMessage):
        role = "assistant"
    elif isinstance(msg, ToolMessage):
        role = "tool"
    elif isinstance(msg, SystemMessage):
        role = "system"
    else:
        role = str(getattr(msg, "type", "assistant"))

    payload: dict[str, Any] = {
        "id": getattr(msg, "id", None) or uuid4().hex,
        "role": role,
        "content": _extract_content_text(msg.content),
    }
    if getattr(msg, "name", None):
        payload["name"] = msg.name
    if isinstance(msg, AIMessage) and msg.tool_calls:
        payload["tool_calls"] = [
            tc
            if isinstance(tc, dict)
            else {
                "id": getattr(tc, "id", ""),
                "name": getattr(tc, "name", ""),
                "args": getattr(tc, "args", {}),
            }
            for tc in msg.tool_calls
        ]
    if isinstance(msg, ToolMessage) and msg.tool_call_id:
        payload["tool_call_id"] = msg.tool_call_id
    return payload


def _count_visible_messages(messages: Sequence[BaseMessage]) -> int:
    return sum(1 for m in messages if isinstance(m, (HumanMessage, AIMessage)))


class EngineRuntime:
    """Manages AgentFlow execution infrastructure, background command worker, and LangGraph runs."""

    def __init__(
        self,
        settings: AgentFlowSettings,
        *,
        bus: EventBus | None = None,
        checkpointer_manager: CheckpointerManager | None = None,
        thread_store: ThreadStore | None = None,
        memory_store: MemoryStore | None = None,
        memory_extractor: AsyncMemoryExtractor | None = None,
        sandbox: SandboxProvider | None = None,
        mcp_manager: MCPManager | None = None,
        skills_registry: SkillsRegistry | None = None,
    ) -> None:
        self.settings = settings
        self.traces = TraceStore(settings.persistence)
        self.bus: EventBus | None = bus
        self.checkpointer_manager = checkpointer_manager or CheckpointerManager(settings)
        self.thread_store = thread_store or ThreadStore(settings)
        self.memory_store = memory_store or MemoryStore(settings)
        self.sandbox = sandbox or create_sandbox(settings)
        self.mcp_manager = mcp_manager or MCPManager(settings.mcp.resolved_config_path())
        self.skills_registry = skills_registry or SkillsRegistry(
            settings.skills.resolved_directories()
        )
        self.subagent_manager = SubagentManager(settings)
        self.memory_extractor = memory_extractor or AsyncMemoryExtractor(
            self.memory_store,
            settings,
            on_memory_updated=self._on_memory_updated,
        )

        self._lifecycle_lock = asyncio.Lock()
        self._started = False
        self._worker_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._snapshot_graph: CompiledStateGraph | None = None
        self._thread_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )
        # Track ALL spawned (pending + active) runs per thread so cancel_run cancels queued runs too
        self._thread_runs: dict[str, set[_ActiveRun]] = defaultdict(set)
        self._run_tasks: set[asyncio.Task[None]] = set()

    async def _on_memory_updated(self, thread_id: str, items: list[MemoryItem]) -> None:
        if self.bus is None or not items:
            return
        event = AgentEvent(
            thread_id=thread_id,
            run_id="memory",
            type=EventType.MEMORY_UPDATED,
            data={
                "count": len(items),
                "memories": [item.model_dump(mode="json") for item in items],
            },
        )
        try:
            await self.bus.publish_event(event)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Failed to publish MEMORY_UPDATED event: %s", exc)

    def _get_thread_lock(self, thread_id: str) -> asyncio.Lock:
        lock = self._thread_locks.get(thread_id)
        if lock is None:
            lock = asyncio.Lock()
            self._thread_locks[thread_id] = lock
        return lock

    async def start(self, *, start_worker: bool = True) -> None:
        """Initialize persistence, bus, MCP, and optionally start the command worker loop."""
        async with self._lifecycle_lock:
            if not self._started:
                self._stop_event.clear()

                if self.bus is None:
                    self.bus = await create_event_bus(self.settings)
                else:
                    await self.bus.connect()

                await self.checkpointer_manager.open()
                await self.thread_store.initialize()
                await self.memory_store.initialize()

                try:
                    await self.mcp_manager.connect_all()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("MCP initial connect encountered an error: %s", exc)

                self._snapshot_graph = build_lead_agent_graph(
                    checkpointer=self.checkpointer_manager.saver,
                )
                self._started = True

            if start_worker and (self._worker_task is None or self._worker_task.done()):
                self._worker_task = asyncio.create_task(
                    self._command_worker_loop(),
                    name="agentflow-engine-worker",
                )

    async def stop(self) -> None:
        """Stop command intake, cancel active/queued runs, and cleanly close all resources."""
        async with self._lifecycle_lock:
            self._stop_event.set()

            # 1. Close EventBus and stop worker FIRST so no new run tasks can be spawned
            if self.bus is not None:
                try:
                    await self.bus.close()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Error closing EventBus: %s", exc)

            if self._worker_task is not None:
                if not self._worker_task.done():
                    self._worker_task.cancel()
                try:
                    await self._worker_task
                except asyncio.CancelledError:
                    pass
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Worker task exited with error: %s", exc)
                finally:
                    self._worker_task = None

            # 2. Signal & cancel ALL pending and active run tasks and subagents
            for thread_id, runs in list(self._thread_runs.items()):
                for active in list(runs):
                    active.cancel_event.set()
                    if not active.task.done():
                        active.task.cancel()
                self.subagent_manager.cancel_thread(thread_id)

            run_tasks = list(self._run_tasks)
            for task in run_tasks:
                if not task.done():
                    task.cancel()
            if run_tasks:
                await asyncio.gather(*run_tasks, return_exceptions=True)
            self._thread_runs.clear()
            self._run_tasks.clear()

            # 3. Shut down remaining subsystems cleanly
            try:
                await self.memory_extractor.close(flush=False)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Error closing AsyncMemoryExtractor: %s", exc)

            try:
                self.subagent_manager.shutdown(wait=False)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Error shutting down SubagentManager: %s", exc)

            try:
                await self.mcp_manager.close()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Error closing MCPManager: %s", exc)

            try:
                self.sandbox.close()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Error closing SandboxProvider: %s", exc)

            for store in (self.checkpointer_manager, self.thread_store, self.memory_store):
                try:
                    await store.close()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Error closing %s: %s", type(store).__name__, exc)

            self._snapshot_graph = None
            self._started = False

    async def submit_run(
        self,
        thread_id: str,
        message: str,
        *,
        user_id: str = "default",
        model_profile: str | None = None,
        run_id: str | None = None,
    ) -> str:
        """Enqueue a new user turn for execution and return its `run_id`."""
        if self.bus is None:
            raise RuntimeError("EngineRuntime is not started; call `await runtime.start()` first.")

        resolved_run_id = run_id or uuid4().hex
        thread = await self.thread_store.get_or_create_thread(thread_id, user_id=user_id)
        if thread.title in _DEFAULT_THREAD_TITLES:
            first_line = message.strip().splitlines()[0] if message.strip() else ""
            if first_line:
                await self.thread_store.update_thread(thread_id, title=first_line[:60])

        cmd = EngineCommand(
            type=EngineCommandType.START_RUN,
            thread_id=thread_id,
            run_id=resolved_run_id,
            user_id=user_id,
            message=message,
            model_profile=model_profile,
        )
        await self.bus.publish_command(cmd)
        return resolved_run_id

    async def submit_resume(
        self,
        thread_id: str,
        answer: str,
        *,
        user_id: str = "default",
        model_profile: str | None = None,
        run_id: str | None = None,
    ) -> str:
        """Enqueue a Human-in-the-Loop clarification resume command and return its `run_id`."""
        if self.bus is None:
            raise RuntimeError("EngineRuntime is not started; call `await runtime.start()` first.")

        resolved_run_id = run_id or uuid4().hex
        await self.thread_store.get_or_create_thread(thread_id, user_id=user_id)

        cmd = EngineCommand(
            type=EngineCommandType.RESUME_RUN,
            thread_id=thread_id,
            run_id=resolved_run_id,
            user_id=user_id,
            resume_payload=answer,
            model_profile=model_profile,
        )
        await self.bus.publish_command(cmd)
        return resolved_run_id

    def _cancel_local_run(self, thread_id: str) -> bool:
        cancelled = False
        runs = list(self._thread_runs.get(thread_id, ()))
        for active in runs:
            active.cancel_event.set()
            if not active.task.done():
                active.task.cancel()
                cancelled = True
        sub_cancelled = self.subagent_manager.cancel_thread(thread_id)
        return cancelled or (sub_cancelled > 0)

    async def cancel_run(self, thread_id: str) -> bool:
        """Cancel all active/queued runs on `thread_id` (locally or via EventBus)."""
        local_cancelled = self._cancel_local_run(thread_id)
        if local_cancelled:
            return True

        # In distributed mode (gateway without local worker), forward cancellation over EventBus
        worker_running = self._worker_task is not None and not self._worker_task.done()
        if not worker_running and self.bus is not None:
            cmd = EngineCommand(
                type=EngineCommandType.CANCEL_RUN,
                thread_id=thread_id,
                run_id=uuid4().hex,
            )
            await self.bus.publish_command(cmd)
            return True

        return False

    async def get_thread_snapshot(self, thread_id: str) -> dict[str, Any]:
        """Read current persisted messages, plan, artifacts, and pending clarification."""
        if self._snapshot_graph is None:
            if not self.checkpointer_manager.is_open:
                await self.checkpointer_manager.open()
            self._snapshot_graph = build_lead_agent_graph(
                checkpointer=self.checkpointer_manager.saver,
            )

        config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}
        snapshot = await self._snapshot_graph.aget_state(config)
        values = getattr(snapshot, "values", None) or {}
        if not isinstance(values, dict):
            values = {}

        raw_messages = values.get("messages") or []
        serialized_messages = [
            _serialize_message(m) for m in raw_messages if isinstance(m, BaseMessage)
        ]
        plan = list(values.get("plan") or [])
        artifacts = list(values.get("artifacts") or [])
        pending_clarification = _extract_interrupt_payload(snapshot) or values.get(
            "pending_clarification"
        )

        return {
            "messages": serialized_messages,
            "plan": plan,
            "pending_clarification": pending_clarification,
            "artifacts": artifacts,
        }

    async def run_forever(self) -> None:
        """Start the standalone Engine worker and run until stopped or interrupted."""
        await self.start(start_worker=True)
        loop = asyncio.get_running_loop()

        def _handle_stop_signal() -> None:
            self._stop_event.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _handle_stop_signal)
            except (NotImplementedError, RuntimeError):
                # Windows event loops do not support add_signal_handler
                pass

        try:
            stop_waiter = asyncio.create_task(self._stop_event.wait())
            waitables: list[asyncio.Task[Any]] = [stop_waiter]
            if self._worker_task is not None:
                waitables.append(self._worker_task)

            done, pending = await asyncio.wait(waitables, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            for d in done:
                if not d.cancelled():
                    exc = d.exception()
                    if exc is not None:
                        raise exc
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    async def _command_worker_loop(self) -> None:
        assert self.bus is not None
        try:
            async for cmd in self.bus.consume_commands():
                if self._stop_event.is_set():
                    break
                if cmd.type == EngineCommandType.CANCEL_RUN:
                    self._cancel_local_run(cmd.thread_id)
                    continue

                if cmd.type in (EngineCommandType.START_RUN, EngineCommandType.RESUME_RUN):
                    cancel_event = threading.Event()
                    holder: list[_ActiveRun] = []
                    task = asyncio.create_task(
                        self._run_command_serialized(cmd, cancel_event, holder),
                        name=f"agentflow-run-{cmd.thread_id}-{cmd.run_id[:8]}",
                    )
                    active = _ActiveRun(run_id=cmd.run_id, task=task, cancel_event=cancel_event)
                    holder.append(active)
                    self._thread_runs[cmd.thread_id].add(active)
                    self._run_tasks.add(task)
                    task.add_done_callback(self._run_tasks.discard)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unhandled error in EngineRuntime command worker loop")

    async def _emit_cancelled(self, cmd: EngineCommand) -> None:
        if self.bus is None:
            return
        try:
            await self.thread_store.update_thread(cmd.thread_id, status="cancelled")
            await self.bus.publish_event(
                AgentEvent(
                    thread_id=cmd.thread_id,
                    run_id=cmd.run_id,
                    type=EventType.DONE,
                    data={"run_id": cmd.run_id, "status": "cancelled"},
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Failed to publish cancellation status for thread '%s': %s", cmd.thread_id, exc)

    async def _run_command_serialized(
        self,
        cmd: EngineCommand,
        cancel_event: threading.Event,
        holder: list[_ActiveRun],
    ) -> None:
        # Hold a strong local ref to the WeakValueDictionary lock while acquired
        thread_lock = self._get_thread_lock(cmd.thread_id)
        try:
            if cancel_event.is_set():
                await self._emit_cancelled(cmd)
                return

            async with thread_lock:
                if cancel_event.is_set():
                    await self._emit_cancelled(cmd)
                    return
                await self._execute_command(cmd, cancel_event)
        except asyncio.CancelledError:
            self.subagent_manager.cancel_thread(cmd.thread_id)
            await self._emit_cancelled(cmd)
        finally:
            if holder:
                active = holder[0]
                runs = self._thread_runs.get(cmd.thread_id)
                if runs is not None:
                    runs.discard(active)
                    if not runs:
                        self._thread_runs.pop(cmd.thread_id, None)

    def _build_middleware_chain(self) -> MiddlewareChain:
        return MiddlewareChain(
            [
                DanglingToolCallFixMiddleware(),
                MemoryInjectionMiddleware(self.memory_store, self.memory_extractor),
                SkillInjectionMiddleware(self.skills_registry),
                TaskPlanningMiddleware(),
                ContextCompressionMiddleware(),
                LoopDetectionMiddleware(),
                ClarificationMiddleware(),
            ]
        )

    def _build_tools_for_run(
        self,
        *,
        cmd: EngineCommand,
        ctx: MiddlewareContext,
        cancel_event: threading.Event,
        model_profile: str | None,
    ) -> list[BaseTool]:
        # Thread-safely buffer artifact & skill notifications on ctx; tools_node drains and
        # emits them deterministically right before TOOL_END so event ordering is guaranteed.
        def _on_artifact_created(virtual_path: str) -> None:
            ctx.append_extra_item("new_artifacts", virtual_path)

        def _on_skill_loaded(meta: SkillMetadata) -> None:
            ctx.append_extra_item(
                "new_loaded_skills",
                {"name": meta.name, "version": meta.version},
            )

        sandbox_tools = build_sandbox_tools(
            self.sandbox,
            cmd.thread_id,
            on_artifact_created=_on_artifact_created,
        )
        search_tools = build_search_tools(self.settings.search)
        planning_tool = build_planning_tool()
        clarification_tool = build_clarification_tool()
        load_skill_tool = self.skills_registry.build_load_skill_tool(
            on_skill_loaded=_on_skill_loaded
        )
        mcp_tools = self.mcp_manager.get_tools()
        knowledge = build_search_tool(self.settings, cmd.user_id)

        subagent_candidate_tools: list[BaseTool] = [
            *sandbox_tools,
            *search_tools,
            knowledge,
            *mcp_tools,
        ]

        def _subagent_tools_factory(profile: SubagentProfile) -> list[BaseTool]:
            return filter_tools_for_profile(profile, subagent_candidate_tools)

        subagent_tool = build_subagent_tool(
            self.subagent_manager,
            thread_id=cmd.thread_id,
            run_id=cmd.run_id,
            tools_factory=_subagent_tools_factory,
            emit_event=ctx.emit_event,
            cancel_event=cancel_event,
            model_profile=model_profile,
        )

        return [
            *sandbox_tools,
            *search_tools,
            knowledge,
            github_repository,
            build_deep_tool(self.settings, cmd.user_id),
            planning_tool,
            clarification_tool,
            load_skill_tool,
            subagent_tool,
            *mcp_tools,
        ]

    async def _resolve_effective_model_profile(
        self,
        cmd: EngineCommand,
        config: dict[str, Any],
    ) -> str | None:
        if cmd.model_profile is not None:
            return cmd.model_profile
        if cmd.type == EngineCommandType.RESUME_RUN and self._snapshot_graph is not None:
            try:
                snapshot = await self._snapshot_graph.aget_state(config)
                values = getattr(snapshot, "values", None) or {}
                if isinstance(values, dict):
                    persisted = values.get("model_profile")
                    if isinstance(persisted, str) and persisted:
                        return persisted
            except Exception as exc:  # noqa: BLE001
                logger.debug("Could not inspect persisted model_profile on resume: %s", exc)
        return None

    async def _execute_command(
        self,
        cmd: EngineCommand,
        cancel_event: threading.Event,
    ) -> None:
        assert self.bus is not None

        profile = cmd.model_profile or self.settings.models.role_routing.lead or self.settings.models.default_profile
        selected = self.settings.models.profiles.get(profile)
        policy = getattr(self.settings, "execution", None)
        trace = Trace(cmd, selected.model if selected else profile, getattr(policy, "strategy", "default"))

        async def _emit(event_type: EventType, data: dict[str, Any]) -> None:
            assert self.bus is not None
            event = AgentEvent(thread_id=cmd.thread_id, run_id=cmd.run_id, type=event_type, data=data)
            trace.observe(event)
            if event_type == EventType.DONE:
                await self.traces.save(trace)
            await self.bus.publish_event(event)

        await self.thread_store.get_or_create_thread(cmd.thread_id, user_id=cmd.user_id)
        await self.thread_store.update_thread(cmd.thread_id, status="running")
        await _emit(
            EventType.RUN_STARTED,
            {
                "run_id": cmd.run_id,
                "thread_id": cmd.thread_id,
                "command_type": cmd.type.value,
            },
        )

        config: dict[str, Any] = {"configurable": {"thread_id": cmd.thread_id}}
        effective_profile = await self._resolve_effective_model_profile(cmd, config)

        if effective_profile in self.settings.models.profiles:
            trace.data["model"] = self.settings.models.profiles[effective_profile].model
        ctx = MiddlewareContext(
            thread_id=cmd.thread_id,
            user_id=cmd.user_id,
            run_id=cmd.run_id,
            settings=self.settings,
            emit_event=_emit,
            model_profile=effective_profile,
        )
        if cmd.type == EngineCommandType.RESUME_RUN:
            ctx.extra["_is_resume"] = True

        try:
            lead_model = create_chat_model(
                self.settings,
                role="lead",
                profile_override=effective_profile,
                streaming=True,
            )
            tools = self._build_tools_for_run(
                cmd=cmd,
                ctx=ctx,
                cancel_event=cancel_event,
                model_profile=effective_profile,
            )
            chain = self._build_middleware_chain()
            graph = build_lead_agent_graph(
                model=lead_model,
                tools=tools,
                middleware_chain=chain,
                ctx=ctx,
                checkpointer=self.checkpointer_manager.saver,
                cancel_event=cancel_event,
            )

            if cmd.type == EngineCommandType.RESUME_RUN:
                graph_input: Any = Command(resume=cmd.resume_payload)
            else:
                graph_input = {
                    "messages": [HumanMessage(content=cmd.message or "")],
                    "thread_id": cmd.thread_id,
                    "user_id": cmd.user_id,
                    "run_id": cmd.run_id,
                    "model_profile": effective_profile,
                    "loop_history": [],
                    "pending_clarification": None,
                }

            async with asyncio.timeout(getattr(policy, "max_seconds", 180)):
                async for _update in graph.astream(
                    graph_input,
                    config=config,
                    stream_mode="updates",
                ):
                    if cancel_event.is_set():
                        raise asyncio.CancelledError("Run cancelled")

            # Inspect persisted state snapshot after stream finishes to detect interrupts cleanly
            state_snapshot = await graph.aget_state(config)
            values = getattr(state_snapshot, "values", None) or {}
            msg_count = _count_visible_messages(values.get("messages") or [])
            interrupt_payload = _extract_interrupt_payload(state_snapshot)

            if interrupt_payload is not None:
                clarification_data = {
                    "question": interrupt_payload["question"],
                    "options": interrupt_payload["options"],
                    "run_id": interrupt_payload.get("run_id") or cmd.run_id,
                }
                await self.thread_store.update_thread(
                    cmd.thread_id,
                    status="interrupted",
                    message_count=msg_count,
                )
                await _emit(EventType.CLARIFICATION_REQUIRED, clarification_data)
                await _emit(
                    EventType.DONE,
                    {"run_id": cmd.run_id, "status": "interrupted"},
                )
            else:
                await self.thread_store.update_thread(
                    cmd.thread_id,
                    status="idle",
                    message_count=msg_count,
                )
                await _emit(
                    EventType.DONE,
                    {"run_id": cmd.run_id, "status": (
                        "partial" if (values.get("verification") or {}).get("passed") is False else "completed"
                    )},
                )

        except asyncio.CancelledError:
            self.subagent_manager.cancel_thread(cmd.thread_id)
            trace.observe(AgentEvent(thread_id=cmd.thread_id, run_id=cmd.run_id,
                                     type=EventType.DONE, data={"status": "cancelled"}))
            await self.traces.save(trace)
            await self._emit_cancelled(cmd)
        except Exception as exc:
            if isinstance(exc, TimeoutError):
                cancel_event.set()
                self.subagent_manager.cancel_thread(cmd.thread_id)
            logger.exception(
                "Run '%s' on thread '%s' failed with unexpected error",
                cmd.run_id,
                cmd.thread_id,
            )
            try:
                await self.thread_store.update_thread(cmd.thread_id, status="error")
                await _emit(
                    EventType.ERROR,
                    {"run_id": cmd.run_id, "error": str(exc) or type(exc).__name__, "failure_type": type(exc).__name__},
                )
                await _emit(
                    EventType.DONE,
                    {"run_id": cmd.run_id, "status": "error"},
                )
            except Exception as report_exc:  # noqa: BLE001
                logger.debug(
                    "Failed to publish error status for thread '%s': %s",
                    cmd.thread_id,
                    report_exc,
                )
