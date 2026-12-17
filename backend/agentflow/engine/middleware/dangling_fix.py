"""Middleware that repairs dangling AIMessage tool_calls lacking ToolMessage responses."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from agentflow.engine.middleware.base import AgentMiddleware, MiddlewareContext
from agentflow.engine.state import AgentState
from agentflow.events import EventType


def _extract_tool_call_meta(tc: Any) -> tuple[str, str]:
    """Extract `(tool_call_id, tool_name)` from either a dict or object tool call."""
    if isinstance(tc, dict):
        tc_id = str(tc.get("id") or "")
        tc_name = str(tc.get("name") or "unknown_tool")
        return tc_id, tc_name
    tc_id = str(getattr(tc, "id", "") or "")
    tc_name = str(getattr(tc, "name", "unknown_tool") or "unknown_tool")
    return tc_id, tc_name


class DanglingToolCallFixMiddleware(AgentMiddleware):
    """Repairs orphaned `AIMessage.tool_calls` before model invocation.

    LLM providers reject conversation histories where an assistant tool-call turn is
    not immediately answered by matching `ToolMessage(tool_call_id=...)` entries
    (for instance after crashes, cancellations, or partial interrupts). This middleware
    inserts synthetic `ToolMessage` placeholders so execution can recover cleanly.
    """

    name: str = "dangling_tool_call_fix"
    priority: int = 10

    async def before_model(
        self,
        messages: list[BaseMessage],
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> list[BaseMessage]:
        if not messages:
            return messages

        repaired: list[BaseMessage] = []
        repaired_ids: list[str] = []
        idx = 0
        total = len(messages)

        while idx < total:
            msg = messages[idx]
            repaired.append(msg)
            idx += 1

            if not isinstance(msg, AIMessage) or not msg.tool_calls:
                continue

            expected: list[tuple[str, str]] = []
            for tc in msg.tool_calls:
                tc_id, tc_name = _extract_tool_call_meta(tc)
                if tc_id:
                    expected.append((tc_id, tc_name))

            if not expected:
                continue

            # Collect immediately following contiguous ToolMessages answering this AIMessage
            answered_ids: set[str] = set()
            while idx < total and isinstance(messages[idx], ToolMessage):
                tool_msg = messages[idx]
                repaired.append(tool_msg)
                if tool_msg.tool_call_id:
                    answered_ids.add(str(tool_msg.tool_call_id))
                idx += 1

            for tc_id, tc_name in expected:
                if tc_id not in answered_ids:
                    repaired_ids.append(tc_id)
                    repaired.append(
                        ToolMessage(
                            content=(
                                f"[System Recovery] Tool call '{tc_name}' (id={tc_id}) "
                                "was interrupted or failed before returning a result. "
                                "Please retry or adjust your approach."
                            ),
                            tool_call_id=tc_id,
                            name=tc_name,
                            additional_kwargs={"synthetic_dangling_fix": True},
                        )
                    )

        if repaired_ids:
            await ctx.emit_event(
                EventType.MIDDLEWARE_EVENT,
                {
                    "middleware": self.name,
                    "action": "repaired_dangling_tool_calls",
                    "repaired_count": len(repaired_ids),
                    "tool_call_ids": repaired_ids,
                },
            )

        return repaired
