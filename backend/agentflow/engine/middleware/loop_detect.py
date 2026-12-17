"""Sliding-window loop detection & circuit-breaker middleware for repeated tool calls."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from langchain_core.messages import ToolMessage

from agentflow.engine.middleware.base import (
    AgentMiddleware,
    MiddlewareContext,
    ToolCallNext,
    ToolCallRequest,
)
from agentflow.events import EventType


def compute_tool_call_hash(tool_name: str, tool_args: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 fingerprint for `(tool_name, canonical_json_args)`."""
    canonical = json.dumps(
        {"tool": tool_name, "args": tool_args},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class LoopDetectionMiddleware(AgentMiddleware):
    """Detects repetitive identical tool invocations with warning + hard circuit-breaker."""

    name: str = "loop_detection"
    priority: int = 60

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        window_size: int | None = None,
        warn_threshold: int | None = None,
        hard_limit: int | None = None,
    ) -> None:
        self._enabled_override = enabled
        self._window_size_override = window_size
        self._warn_threshold_override = warn_threshold
        self._hard_limit_override = hard_limit

    def _resolve_params(self, ctx: MiddlewareContext) -> tuple[bool, int, int, int]:
        cfg = ctx.settings.middleware.loop_detection
        enabled = cfg.enabled if self._enabled_override is None else self._enabled_override
        window_size = cfg.window_size if self._window_size_override is None else self._window_size_override
        warn_threshold = (
            cfg.warn_threshold if self._warn_threshold_override is None else self._warn_threshold_override
        )
        hard_limit = cfg.hard_limit if self._hard_limit_override is None else self._hard_limit_override
        return bool(enabled), max(1, int(window_size)), max(1, int(warn_threshold)), max(1, int(hard_limit))

    async def wrap_tool_call(
        self,
        request: ToolCallRequest,
        call_next: ToolCallNext,
        ctx: MiddlewareContext,
    ) -> ToolMessage:
        enabled, window_size, warn_threshold, hard_limit = self._resolve_params(ctx)
        if not enabled or request.tool_name == "ask_clarification":
            return await call_next(request)

        history: list[str] = list(
            ctx.extra.get("loop_history", request.state.get("loop_history") or [])
        )
        signature = compute_tool_call_hash(request.tool_name, request.tool_args)
        history.append(signature)
        if len(history) > window_size:
            history = history[-window_size:]

        ctx.extra["loop_history"] = history
        request.state["loop_history"] = history
        count = history.count(signature)

        if count >= hard_limit:
            await ctx.emit_event(
                EventType.MIDDLEWARE_EVENT,
                {
                    "middleware": self.name,
                    "action": "circuit_breaker_triggered",
                    "tool_name": request.tool_name,
                    "count": count,
                    "hard_limit": hard_limit,
                    "signature": signature,
                },
            )
            return ToolMessage(
                content=(
                    f"[LoopDetection Circuit Breaker] Tool '{request.tool_name}' has been called "
                    f"{count} times with identical arguments in the recent window (limit={hard_limit}). "
                    "Execution was blocked to prevent an infinite loop. You MUST pivot your strategy, "
                    "use different arguments or another tool, or synthesize your final answer now."
                ),
                tool_call_id=request.tool_call_id,
                name=request.tool_name,
                additional_kwargs={"loop_circuit_broken": True, "loop_count": count},
            )

        result = await call_next(request)

        if count >= warn_threshold:
            await ctx.emit_event(
                EventType.MIDDLEWARE_EVENT,
                {
                    "middleware": self.name,
                    "action": "loop_warning",
                    "tool_name": request.tool_name,
                    "count": count,
                    "warn_threshold": warn_threshold,
                    "hard_limit": hard_limit,
                    "signature": signature,
                },
            )
            warning_note = (
                f"\n\n[LoopDetection Warning] You have invoked '{request.tool_name}' with "
                f"identical arguments {count} times in the last {window_size} tool calls "
                f"(hard limit: {hard_limit}). Reflect on why progress stalled and change your "
                "approach or summarize findings."
            )
            extra_kwargs = dict(result.additional_kwargs)
            extra_kwargs["loop_warning"] = True
            extra_kwargs["loop_count"] = count
            return ToolMessage(
                content=f"{result.content}{warning_note}",
                tool_call_id=result.tool_call_id,
                name=result.name,
                additional_kwargs=extra_kwargs,
            )

        return result
