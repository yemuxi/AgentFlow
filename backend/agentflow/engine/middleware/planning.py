"""Middleware managing dynamic task planning prompt injection and plan updates."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import BaseMessage, SystemMessage, ToolMessage
from pydantic import ValidationError

from agentflow.engine.middleware.base import (
    AgentMiddleware,
    MiddlewareContext,
    ToolCallNext,
    ToolCallRequest,
)
from agentflow.engine.state import AgentState
from agentflow.events import EventType
from agentflow.tools.planning import PlanStep

_PLAN_HEADER = "## Current Execution Plan"


def format_plan_checklist(plan: list[dict[str, Any]]) -> str:
    """Render structured plan steps as a concise Markdown checklist."""
    lines = [_PLAN_HEADER]
    for idx, step in enumerate(plan, start=1):
        step_id = str(step.get("id") or idx)
        title = str(step.get("title") or "").strip()
        status = str(step.get("status") or "pending")
        notes = step.get("notes")
        note_suffix = f" — {notes}" if notes else ""
        lines.append(f"- [{status}] ({step_id}) {title}{note_suffix}")
    return "\n".join(lines)


def _normalize_plan_steps(raw_steps: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_steps, list):
        return []
    validated: list[dict[str, Any]] = []
    for idx, raw_step in enumerate(raw_steps, start=1):
        if isinstance(raw_step, PlanStep):
            validated.append(raw_step.model_dump(exclude_none=True))
        elif isinstance(raw_step, dict):
            candidate = dict(raw_step)
            candidate.setdefault("id", str(idx))
            try:
                step = PlanStep.model_validate(candidate)
                validated.append(step.model_dump(exclude_none=True))
            except ValidationError:
                continue
    return validated


class TaskPlanningMiddleware(AgentMiddleware):
    """Injects the active plan checklist before model calls and tracks `update_plan` tool results."""

    name: str = "task_planning"
    priority: int = 40

    def __init__(self, *, enabled: bool | None = None) -> None:
        self._enabled_override = enabled

    def _is_enabled(self, ctx: MiddlewareContext) -> bool:
        if self._enabled_override is not None:
            return self._enabled_override
        return bool(ctx.settings.middleware.planning.enabled)

    async def before_model(
        self,
        messages: list[BaseMessage],
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> list[BaseMessage]:
        if not self._is_enabled(ctx):
            return messages

        plan = list(state.get("plan") or [])
        if not plan:
            return messages

        checklist = format_plan_checklist(plan)
        updated = list(messages)
        if updated and isinstance(updated[0], SystemMessage):
            existing_text = str(updated[0].content)
            if _PLAN_HEADER not in existing_text:
                updated[0] = SystemMessage(
                    content=f"{existing_text}\n\n{checklist}",
                    additional_kwargs=dict(updated[0].additional_kwargs),
                )
        else:
            updated.insert(0, SystemMessage(content=checklist))
        return updated

    async def wrap_tool_call(
        self,
        request: ToolCallRequest,
        call_next: ToolCallNext,
        ctx: MiddlewareContext,
    ) -> ToolMessage:
        result = await call_next(request)

        if not self._is_enabled(ctx) or request.tool_name != "update_plan":
            return result

        if result.additional_kwargs.get("loop_circuit_broken"):
            return result

        content_str = str(result.content or "")
        if content_str.startswith("Error:"):
            return result

        normalized = _normalize_plan_steps(request.tool_args.get("steps"))
        if normalized:
            ctx.extra["latest_plan"] = normalized
            request.state["plan"] = normalized
            await ctx.emit_event(
                EventType.PLAN_UPDATE,
                {"steps": normalized},
            )

        return result
