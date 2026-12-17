"""Dynamic task planning tool (`update_plan`) and PlanStep schema."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError


class PlanStep(BaseModel):
    """A single structured milestone in the agent's execution plan."""

    id: str = Field(description="Unique step identifier (e.g., '1', '2', '3').")
    title: str = Field(description="Concise actionable description of the step.")
    status: Literal["pending", "in_progress", "completed", "blocked", "failed"] = Field(
        default="pending",
        description="Current execution status of this step.",
    )
    notes: str | None = Field(
        default=None,
        description="Optional short progress note or outcome detail.",
    )


class _UpdatePlanInput(BaseModel):
    steps: list[dict[str, Any]] = Field(
        description=(
            "Ordered list of plan step objects, each with 'id', 'title', "
            "'status' (pending|in_progress|completed|blocked|failed), and optional 'notes'."
        )
    )


def build_planning_tool(
    on_plan_update: Callable[[list[PlanStep]], None] | None = None,
) -> BaseTool:
    """Build the `update_plan(steps)` LangChain tool emitting validated PlanStep updates."""

    def _update_plan(steps: list[dict[str, Any]]) -> str:
        validated: list[PlanStep] = []
        try:
            for idx, raw_step in enumerate(steps, start=1):
                if isinstance(raw_step, PlanStep):
                    validated.append(raw_step)
                elif isinstance(raw_step, dict):
                    normalized = dict(raw_step)
                    normalized.setdefault("id", str(idx))
                    validated.append(PlanStep.model_validate(normalized))
                else:
                    return (
                        f"Error: Invalid plan step at index {idx - 1}: "
                        "expected dict or PlanStep with 'id', 'title', and 'status'."
                    )
        except (ValidationError, ValueError, TypeError) as exc:
            return f"Error: Invalid plan payload: {exc}"

        if on_plan_update is not None:
            on_plan_update(validated)

        lines = [f"Plan updated ({len(validated)} steps):"]
        for step in validated:
            note_part = f" — {step.notes}" if step.notes else ""
            lines.append(f"- [{step.status}] ({step.id}) {step.title}{note_part}")
        return "\n".join(lines)

    return StructuredTool.from_function(
        func=_update_plan,
        name="update_plan",
        description=(
            "Create or update the structured step-by-step execution plan shown to the user. "
            "Call this before multi-step work and as steps transition between pending, in_progress, and completed."
        ),
        args_schema=_UpdatePlanInput,
    )
