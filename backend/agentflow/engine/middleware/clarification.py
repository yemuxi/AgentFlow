"""Clarification middleware — SINGLE OWNER of LangGraph `interrupt()` for HITL pause/resume."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import interrupt

from agentflow.engine.middleware.base import (
    AgentMiddleware,
    MiddlewareContext,
    ToolCallNext,
    ToolCallRequest,
)
from agentflow.engine.state import AgentState
from agentflow.events import EventType


def _tool_call_name(tc: Any) -> str:
    if isinstance(tc, dict):
        return str(tc.get("name") or "")
    return str(getattr(tc, "name", "") or "")


class ClarificationMiddleware(AgentMiddleware):
    """Owns LangGraph `interrupt()` for `ask_clarification` and strips sibling tool calls."""

    name: str = "clarification"
    priority: int = 70

    def __init__(self, *, enabled: bool | None = None) -> None:
        self._enabled_override = enabled

    def _is_enabled(self, ctx: MiddlewareContext) -> bool:
        if self._enabled_override is not None:
            return self._enabled_override
        return bool(ctx.settings.middleware.clarification.enabled)

    async def after_model(
        self,
        response: AIMessage,
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> AIMessage:
        if not self._is_enabled(ctx) or not response.tool_calls or len(response.tool_calls) <= 1:
            return response

        clarification_call = next(
            (tc for tc in response.tool_calls if _tool_call_name(tc) == "ask_clarification"),
            None,
        )
        if clarification_call is None:
            return response

        stripped_count = len(response.tool_calls) - 1
        await ctx.emit_event(
            EventType.MIDDLEWARE_EVENT,
            {
                "middleware": self.name,
                "action": "stripped_sibling_tool_calls",
                "stripped_count": stripped_count,
            },
        )
        return response.model_copy(update={"tool_calls": [clarification_call]})

    async def wrap_tool_call(
        self,
        request: ToolCallRequest,
        call_next: ToolCallNext,
        ctx: MiddlewareContext,
    ) -> ToolMessage:
        if request.tool_name != "ask_clarification" or not self._is_enabled(ctx):
            return await call_next(request)

        question = str(request.tool_args.get("question") or "Please clarify your requirements.")
        raw_options = request.tool_args.get("options")
        options = [str(opt) for opt in raw_options] if isinstance(raw_options, list) else []

        # Single owner of LangGraph interrupt(). Do NOT emit CLARIFICATION_REQUIRED SSE here
        # because LangGraph replays this node on resume; EngineRuntime emits it once on pause.
        answer = interrupt(
            {
                "type": "clarification",
                "question": question,
                "options": options,
                "run_id": ctx.run_id,
            }
        )
        return ToolMessage(
            content=str(answer),
            tool_call_id=request.tool_call_id,
            name="ask_clarification",
        )
