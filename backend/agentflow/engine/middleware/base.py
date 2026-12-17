"""Pluggable onion/hook middleware abstractions for AgentFlow's LangGraph Engine."""

from __future__ import annotations

import threading
from abc import ABC
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from agentflow.config.settings import AgentFlowSettings
from agentflow.engine.state import AgentState
from agentflow.events import EventType

EmitEventFn = Callable[[EventType, dict[str, Any]], Awaitable[None]]
ToolCallNext = Callable[["ToolCallRequest"], Awaitable[ToolMessage]]


@dataclass
class MiddlewareContext:
    """Per-run execution context shared across all middleware hooks."""

    thread_id: str
    user_id: str
    run_id: str
    settings: AgentFlowSettings
    emit_event: EmitEventFn
    model_profile: str | None = None
    system_prompt_parts: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def append_extra_item(self, key: str, value: Any) -> None:
        """Thread-safely append an item to a list stored under `extra[key]`."""
        with self._lock:
            items = self.extra.setdefault(key, [])
            if isinstance(items, list):
                items.append(value)

    def drain_extra_items(self, key: str) -> list[Any]:
        """Thread-safely pop and return all items buffered under `extra[key]`."""
        with self._lock:
            raw = self.extra.pop(key, None)
            if isinstance(raw, list):
                return list(raw)
            return []


@dataclass
class ToolCallRequest:
    """Normalized request payload passed through the `wrap_tool_call` onion chain."""

    tool_name: str
    tool_args: dict[str, Any]
    tool_call_id: str
    state: AgentState


class AgentMiddleware(ABC):
    """Base class for pluggable execution middlewares ordered by ascending `priority`."""

    name: str = "base_middleware"
    priority: int = 50

    async def before_agent(self, state: AgentState, ctx: MiddlewareContext) -> dict[str, Any]:
        """Run once at graph preparation before the first model turn."""
        return {}

    async def before_model(
        self,
        messages: list[BaseMessage],
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> list[BaseMessage]:
        """Inspect or transform the message list right before each LLM call."""
        return messages

    async def after_model(
        self,
        response: AIMessage,
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> AIMessage:
        """Inspect or transform the model's response right after streaming completes."""
        return response

    async def wrap_tool_call(
        self,
        request: ToolCallRequest,
        call_next: ToolCallNext,
        ctx: MiddlewareContext,
    ) -> ToolMessage:
        """Wrap tool invocation in onion order.

        IMPORTANT: Implementations MUST NEVER catch `langgraph.errors.GraphInterrupt`,
        `langgraph.errors.GraphBubbleUp`, or `BaseException` subclasses such as
        `asyncio.CancelledError`.
        """
        return await call_next(request)

    async def after_agent(self, state: AgentState, ctx: MiddlewareContext) -> None:
        """Run once during finalization after the agent finishes producing its answer."""
        return


class MiddlewareChain:
    """Priority-ordered middleware pipeline with onion-style `wrap_tool_call` composition."""

    def __init__(self, middlewares: Sequence[AgentMiddleware] = ()) -> None:
        indexed = list(enumerate(middlewares))
        indexed.sort(key=lambda pair: (pair[1].priority, pair[0]))
        self._middlewares: tuple[AgentMiddleware, ...] = tuple(mw for _, mw in indexed)

    @property
    def middlewares(self) -> tuple[AgentMiddleware, ...]:
        """Return registered middlewares sorted by ascending priority."""
        return self._middlewares

    async def run_before_agent(
        self,
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> dict[str, Any]:
        """Run `before_agent` hooks in priority order and merge returned state updates."""
        merged_updates: dict[str, Any] = {}
        working_state: AgentState = dict(state)  # type: ignore[assignment]
        for mw in self._middlewares:
            updates = await mw.before_agent(working_state, ctx)
            if updates:
                merged_updates.update(updates)
                working_state.update(updates)  # type: ignore[typeddict-item]
        return merged_updates

    async def run_before_model(
        self,
        messages: list[BaseMessage],
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> list[BaseMessage]:
        """Run `before_model` hooks sequentially in priority order."""
        current = list(messages)
        for mw in self._middlewares:
            current = await mw.before_model(current, state, ctx)
        return current

    async def run_after_model(
        self,
        response: AIMessage,
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> AIMessage:
        """Run `after_model` hooks sequentially in priority order."""
        current = response
        for mw in self._middlewares:
            current = await mw.after_model(current, state, ctx)
        return current

    async def run_wrap_tool_call(
        self,
        request: ToolCallRequest,
        execute_tool: ToolCallNext,
        ctx: MiddlewareContext,
    ) -> ToolMessage:
        """Compose `wrap_tool_call` in onion order (lowest priority outermost).

        Deliberately performs zero exception swallowing so `GraphInterrupt`,
        `GraphBubbleUp`, and `CancelledError` propagate untouched.
        """
        handler: ToolCallNext = execute_tool
        for mw in reversed(self._middlewares):
            next_handler = handler
            current_mw = mw

            async def _onion_layer(
                req: ToolCallRequest,
                _mw: AgentMiddleware = current_mw,
                _next: ToolCallNext = next_handler,
            ) -> ToolMessage:
                return await _mw.wrap_tool_call(req, _next, ctx)

            handler = _onion_layer

        return await handler(request)

    async def run_after_agent(
        self,
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> None:
        """Run `after_agent` hooks in priority order."""
        for mw in self._middlewares:
            await mw.after_agent(state, ctx)
