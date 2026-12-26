"""Token-budget-aware context compression middleware with persisted summary watermark."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.errors import GraphBubbleUp, GraphInterrupt

from agentflow.engine.middleware.base import AgentMiddleware, MiddlewareContext
from agentflow.engine.state import AgentState
from agentflow.events import EventType
from agentflow.models.factory import create_chat_model

logger = logging.getLogger(__name__)

COMPRESSION_SYSTEM_PROMPT = (
    "You compress conversation history for an AI agent execution session "
    "(context_summary_request). Produce a concise, factual summary preserving "
    "user goals, decisions, verified tool outputs, file paths, and open tasks."
)


@lru_cache(maxsize=1)
def _load_tiktoken_encoding() -> Any | None:
    try:
        # get_encoding downloads the BPE on a cache miss, blocking the event loop.
        # Only use the validated local cl100k cache. Otherwise use the estimator.
        cache = os.getenv("TIKTOKEN_CACHE_DIR", os.getenv(
            "DATA_GYM_CACHE_DIR", str(Path(tempfile.gettempdir()) / "data-gym-cache")
        ))
        url = b"https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
        target = Path(cache) / hashlib.sha1(url, usedforsecurity=False).hexdigest()
        if not cache or not target.is_file():
            return None
        if hashlib.sha256(target.read_bytes()).hexdigest() != (
            "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
        ):
            return None
        import tiktoken

        return tiktoken.get_encoding("cl100k_base")
    except Exception:  # noqa: BLE001
        return None


def count_text_tokens(text: str) -> int:
    """Count tokens using tiktoken `cl100k_base` with a char/4 fallback."""
    if not text:
        return 0
    enc = _load_tiktoken_encoding()
    if enc is not None:
        try:
            return len(enc.encode(text, disallowed_special=()))
        except Exception as exc:  # noqa: BLE001
            logger.debug("tiktoken encoding failed; falling back to char estimate: %s", exc)
    return max(1, len(text) // 4)


def _message_to_text(msg: BaseMessage) -> str:
    content = msg.content
    if isinstance(content, str):
        base = content
    elif isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        base = "\n".join(p for p in parts if p)
    else:
        base = str(content)

    if isinstance(msg, AIMessage) and msg.tool_calls:
        try:
            tc_str = json.dumps(msg.tool_calls, ensure_ascii=False, default=str)
        except Exception:  # noqa: BLE001
            tc_str = str(msg.tool_calls)
        return f"{base}\n{tc_str}".strip()
    return base


def count_messages_tokens(messages: Sequence[BaseMessage]) -> int:
    """Estimate total token count across a sequence of LangChain messages."""
    total = 0
    for msg in messages:
        total += 4 + count_text_tokens(_message_to_text(msg))
    return total


def _find_safe_split_index(conv_messages: list[BaseMessage], keep_recent: int) -> int:
    """Compute a split index that never separates an AIMessage(tool_calls) from its ToolMessages."""
    if keep_recent <= 0:
        keep_recent = 1
    split_idx = len(conv_messages) - keep_recent
    if split_idx <= 0:
        return 0

    # Walk backward if the boundary lands on a ToolMessage so its preceding AIMessage stays paired
    while split_idx > 0 and isinstance(conv_messages[split_idx], ToolMessage):
        split_idx -= 1

    return max(0, split_idx)


def _render_transcript_for_summary(messages: Sequence[BaseMessage]) -> str:
    lines: list[str] = []
    for msg in messages:
        role = getattr(msg, "type", msg.__class__.__name__).lower()
        text = _message_to_text(msg)
        if len(text) > 1500:
            text = text[:1500] + "..."
        lines.append(f"[{role}]: {text}")
    return "\n".join(lines)


class ContextCompressionMiddleware(AgentMiddleware):
    """Compresses older conversation turns with persisted watermark so turns are not re-summarized."""

    name: str = "context_compression"
    priority: int = 50

    def __init__(
        self,
        *,
        model: BaseChatModel | None = None,
        enabled: bool | None = None,
        max_context_tokens: int | None = None,
        trigger_ratio: float | None = None,
        keep_recent_messages: int | None = None,
    ) -> None:
        self._model = model
        self._enabled_override = enabled
        self._max_context_tokens_override = max_context_tokens
        self._trigger_ratio_override = trigger_ratio
        self._keep_recent_override = keep_recent_messages

    def _resolve_params(self, ctx: MiddlewareContext) -> tuple[bool, int, float, int]:
        cfg = ctx.settings.middleware.compression
        enabled = cfg.enabled if self._enabled_override is None else self._enabled_override
        max_tokens = (
            cfg.max_context_tokens
            if self._max_context_tokens_override is None
            else self._max_context_tokens_override
        )
        trigger_ratio = (
            cfg.trigger_ratio
            if self._trigger_ratio_override is None
            else self._trigger_ratio_override
        )
        keep_recent = (
            cfg.keep_recent_messages
            if self._keep_recent_override is None
            else self._keep_recent_override
        )
        return bool(enabled), int(max_tokens), float(trigger_ratio), int(keep_recent)

    def _get_summarizer_model(self, ctx: MiddlewareContext) -> BaseChatModel:
        if self._model is not None:
            return self._model
        return create_chat_model(
            ctx.settings,
            role="summarizer",
            profile_override=ctx.model_profile,
            streaming=False,
        )

    async def before_model(
        self,
        messages: list[BaseMessage],
        state: AgentState,
        ctx: MiddlewareContext,
    ) -> list[BaseMessage]:
        enabled, max_tokens, trigger_ratio, keep_recent = self._resolve_params(ctx)
        cfg = ctx.settings.execution
        if not enabled or not messages or cfg.max_tokens is not None or cfg.max_cost_usd is not None:
            return messages

        # Separate leading primary system prompt(s) from conversation history
        leading_system: list[BaseMessage] = []
        conv_start = 0
        while (
            conv_start < len(messages)
            and isinstance(messages[conv_start], SystemMessage)
            and not messages[conv_start].additional_kwargs.get("is_context_summary")
        ):
            leading_system.append(messages[conv_start])
            conv_start += 1

        conv_messages = messages[conv_start:]

        # Apply persisted summary + watermark BEFORE counting tokens so already-compressed turns
        # do not re-trigger the summarizer on subsequent steps.
        persisted_summary = str(
            ctx.extra.get("context_summary", state.get("context_summary") or "")
        ).strip()
        raw_watermark = ctx.extra.get(
            "compressed_until_index", state.get("compressed_until_index") or 0
        )
        watermark = max(0, min(int(raw_watermark), len(conv_messages)))

        if persisted_summary and watermark > 0:
            persisted_summary_msg = SystemMessage(
                content=f"## Compressed Conversation History\n{persisted_summary}",
                additional_kwargs={"is_context_summary": True},
            )
            unsummarized = conv_messages[watermark:]
            effective_messages: list[BaseMessage] = [
                *leading_system,
                persisted_summary_msg,
                *unsummarized,
            ]
        else:
            watermark = 0
            persisted_summary = ""
            unsummarized = conv_messages
            effective_messages = [*leading_system, *unsummarized]

        if len(unsummarized) <= keep_recent + 2:
            return effective_messages

        tokens_before = count_messages_tokens(effective_messages)
        threshold = int(max_tokens * trigger_ratio)
        if tokens_before <= threshold:
            return effective_messages

        delta_split = _find_safe_split_index(unsummarized, keep_recent)
        if delta_split <= 0:
            return effective_messages

        newly_aged = unsummarized[:delta_split]
        recent_turns = unsummarized[delta_split:]
        delta_transcript = _render_transcript_for_summary(newly_aged)
        if persisted_summary:
            transcript = (
                f"[previous_summary]: {persisted_summary}\n\n"
                f"[newly_aged_turns]:\n{delta_transcript}"
            )
        else:
            transcript = delta_transcript

        summary_prompt: list[BaseMessage] = [
            SystemMessage(content=COMPRESSION_SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    "Please compress the following earlier conversation turns into a concise, "
                    "structured summary preserving all essential facts and outcomes:\n\n"
                    f"{transcript}"
                )
            ),
        ]

        try:
            summarizer = self._get_summarizer_model(ctx)
            response = await summarizer.ainvoke(summary_prompt)
            summary_text = str(getattr(response, "content", response)).strip()
        except (GraphBubbleUp, GraphInterrupt):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Context compression summarizer failed (%s); using extractive fallback", exc)
            summary_text = (
                "[Fallback Extractive Summary] Earlier turns truncated due to context budget:\n"
                + transcript[:800]
            )

        if not summary_text:
            summary_text = "[Compressed Context Summary] Earlier conversation turns condensed."

        new_watermark = watermark + delta_split
        summary_message = SystemMessage(
            content=f"## Compressed Conversation History\n{summary_text}",
            additional_kwargs={"is_context_summary": True},
        )
        compressed_messages = [*leading_system, summary_message, *recent_turns]
        tokens_after = count_messages_tokens(compressed_messages)

        prev_count = int(ctx.extra.get("compression_count", state.get("compression_count", 0)))
        ctx.extra["compression_count"] = prev_count + 1
        ctx.extra["context_summary"] = summary_text
        ctx.extra["compressed_until_index"] = new_watermark

        await ctx.emit_event(
            EventType.MIDDLEWARE_EVENT,
            {
                "middleware": self.name,
                "action": "compressed_context",
                "tokens_before": tokens_before,
                "tokens_after": tokens_after,
                "threshold": threshold,
                "summarized_messages": len(newly_aged),
                "kept_messages": len(recent_turns),
                "compressed_until_index": new_watermark,
                "compression_count": prev_count + 1,
            },
        )
        return compressed_messages
