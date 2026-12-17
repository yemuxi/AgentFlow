"""LangChain StructuredTool wrapper (`dispatch_subagents`) for parallel subagent execution."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError

from agentflow.engine.subagents.manager import (
    SubagentEmitFn,
    SubagentManager,
    SubagentRecord,
    SubagentTaskSpec,
    ToolsFactoryFn,
)


class _DispatchSubagentsInput(BaseModel):
    tasks: list[dict[str, Any]] = Field(
        description=(
            "List of independent subtasks to execute concurrently. Each item should include "
            "'profile' ('researcher'|'analyst'|'general'), 'title', 'instruction', and "
            "optional 'timeout_seconds'."
        )
    )


def _format_subagent_results(records: list[SubagentRecord]) -> str:
    payload = [
        {
            "subagent_id": rec.subagent_id,
            "profile": rec.profile,
            "title": rec.title,
            "status": rec.status.value,
            "duration_ms": rec.duration_ms,
            "summary": rec.summary,
            "error": rec.error,
        }
        for rec in records
    ]
    return json.dumps({"subagents": payload}, ensure_ascii=False, indent=2)


def build_subagent_tool(
    manager: SubagentManager,
    *,
    thread_id: str,
    run_id: str,
    tools_factory: ToolsFactoryFn | None = None,
    emit_event: SubagentEmitFn | None = None,
    cancel_event: threading.Event | None = None,
    model_profile: str | None = None,
) -> BaseTool:
    """Build the `dispatch_subagents` StructuredTool bound to the current run."""

    def _validate_tasks(tasks: list[dict[str, Any]]) -> list[SubagentTaskSpec]:
        specs: list[SubagentTaskSpec] = []
        for raw in tasks:
            if isinstance(raw, SubagentTaskSpec):
                specs.append(raw)
            else:
                specs.append(SubagentTaskSpec.model_validate(raw))
        return specs

    def _sync_dispatch(tasks: list[dict[str, Any]]) -> str:
        try:
            specs = _validate_tasks(tasks)
        except (ValidationError, ValueError, TypeError) as exc:
            return f"Error: Invalid subagent task payload: {exc}"

        records = manager.dispatch_batch(
            thread_id=thread_id,
            run_id=run_id,
            tasks=specs,
            tools_factory=tools_factory,
            emit_event=emit_event,
            loop=None,
            cancel_event=cancel_event,
            model_profile=model_profile,
        )
        return _format_subagent_results(records)

    async def _async_dispatch(tasks: list[dict[str, Any]]) -> str:
        try:
            specs = _validate_tasks(tasks)
        except (ValidationError, ValueError, TypeError) as exc:
            return f"Error: Invalid subagent task payload: {exc}"

        loop = asyncio.get_running_loop()

        def _call_batch() -> list[SubagentRecord]:
            return manager.dispatch_batch(
                thread_id,
                run_id,
                specs,
                tools_factory,
                emit_event,
                loop,
                cancel_event,
                model_profile=model_profile,
            )

        records = await asyncio.to_thread(_call_batch)
        return _format_subagent_results(records)

    return StructuredTool(
        name="dispatch_subagents",
        description=(
            "Dispatch one or more independent subtasks to isolated worker subagents "
            "('researcher', 'analyst', or 'general') in parallel and collect their results."
        ),
        args_schema=_DispatchSubagentsInput,
        func=_sync_dispatch,
        coroutine=_async_dispatch,
    )
