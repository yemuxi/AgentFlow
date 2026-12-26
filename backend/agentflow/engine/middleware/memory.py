"""Middleware for long-term user memory retrieval and async post-run extraction."""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage

from agentflow.engine.middleware.base import AgentMiddleware, MiddlewareContext
from agentflow.engine.state import AgentState
from agentflow.events import EventType
from agentflow.memory.extractor import AsyncMemoryExtractor
from agentflow.persistence.memory_store import MemoryItem, MemoryStore

logger = logging.getLogger(__name__)


def _latest_human_query(messages: list[BaseMessage]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            content = msg.content
            if isinstance(content, str):
                return content.strip()
            return str(content).strip()
    return ""


def _format_memories_section(items: list[MemoryItem]) -> str:
    lines = [
        "## Long-Term User Memory",
        "Use the following remembered facts and preferences when relevant (do not fabricate beyond them):",
    ]
    for item in items:
        lines.append(f"- [{item.category}] **{item.key}**: {item.content}")
    return "\n".join(lines)


class MemoryInjectionMiddleware(AgentMiddleware):
    """Injects relevant long-term memories before agent execution and schedules extraction after."""

    name: str = "memory_injection"
    priority: int = 20

    def __init__(
        self,
        memory_store: MemoryStore | None = None,
        memory_extractor: AsyncMemoryExtractor | None = None,
        *,
        enabled: bool | None = None,
        max_injected_items: int | None = None,
    ) -> None:
        self.memory_store = memory_store
        self.memory_extractor = memory_extractor
        self._enabled_override = enabled
        self._max_items_override = max_injected_items

    def _is_enabled(self, ctx: MiddlewareContext) -> bool:
        if self._enabled_override is not None:
            return self._enabled_override
        return bool(ctx.settings.middleware.memory_injection.enabled)

    async def before_agent(self, state: AgentState, ctx: MiddlewareContext) -> dict[str, Any]:
        if not self._is_enabled(ctx) or self.memory_store is None:
            return {}

        limit = (
            self._max_items_override
            if self._max_items_override is not None
            else ctx.settings.middleware.memory_injection.max_injected_items
        )
        if limit <= 0:
            return {}

        query = _latest_human_query(list(state.get("messages") or []))
        try:
            items = await self.memory_store.get_relevant_memories(
                ctx.user_id,
                query=query,
                limit=limit,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to retrieve long-term memories for user '%s': %s", ctx.user_id, exc
            )
            return {}

        if items:
            ctx.system_prompt_parts.append(_format_memories_section(items))
            await ctx.emit_event(
                EventType.MIDDLEWARE_EVENT,
                {
                    "middleware": self.name,
                    "action": "injected_memories",
                    "count": len(items),
                    "user_id": ctx.user_id,
                },
            )
        return {}

    async def after_agent(self, state: AgentState, ctx: MiddlewareContext) -> None:
        if not self._is_enabled(ctx) or self.memory_extractor is None:
            return

        messages = list(state.get("messages") or [])
        from agentflow.engine.routing import command

        cfg = ctx.settings.execution
        if (
            not messages
            or command(_latest_human_query(messages))
            or cfg.max_tokens is not None
            or cfg.max_cost_usd is not None
        ):
            return

        try:
            self.memory_extractor.schedule_extraction(ctx.user_id, ctx.thread_id, messages)
            await ctx.emit_event(
                EventType.MIDDLEWARE_EVENT,
                {
                    "middleware": self.name,
                    "action": "scheduled_memory_extraction",
                    "user_id": ctx.user_id,
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to schedule async memory extraction for thread '%s': %s",
                ctx.thread_id,
                exc,
            )
