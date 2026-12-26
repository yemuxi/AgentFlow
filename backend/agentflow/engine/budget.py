"""Per-run limits shared across lead and worker threads, never across conversations."""

from __future__ import annotations

import threading
from contextvars import ContextVar
from typing import Any

from agentflow.config.settings import ExecutionConfig


class BudgetExceeded(RuntimeError):
    pass


class RunBudget:
    """Gate future calls on observed usage. In-flight calls can exceed a soft token/cost cap."""

    def __init__(self, config: ExecutionConfig) -> None:
        self.config = config
        self.lock = threading.Lock()
        self.tools = self.workers = self.tokens = 0
        self.usd = 0.0
        self.missing_tokens = self.missing_cost = False

    def before_model(self, model: str) -> None:
        with self.lock:
            cfg = self.config
            if cfg.max_tokens is not None and (
                self.missing_tokens or self.tokens >= cfg.max_tokens
            ):
                raise BudgetExceeded("Token limit reached or usage unavailable")
            if cfg.max_cost_usd is not None and (
                model not in cfg.prices or self.missing_cost or self.usd >= cfg.max_cost_usd
            ):
                raise BudgetExceeded("Cost limit reached or price/usage unavailable")

    def before_tool(self, workers: int = 0) -> None:
        with self.lock:
            if self.tools >= self.config.max_tool_calls:
                raise BudgetExceeded("Tool call limit reached")
            if self.workers + workers > self.config.max_subagents:
                raise BudgetExceeded("Subagent limit reached")
            self.workers += workers
            self.tools += 1

    def usage(self, model: str, response: Any, subagent_id: str | None = None) -> dict[str, Any]:
        meta = getattr(response, "usage_metadata", None) or {}
        info = getattr(response, "response_metadata", None) or {}
        raw = info.get("token_usage") or {}
        inputs = meta.get("input_tokens", raw.get("prompt_tokens"))
        outputs = meta.get("output_tokens", raw.get("completion_tokens"))
        cached = (meta.get("input_token_details") or {}).get(
            "cache_read", (raw.get("prompt_tokens_details") or {}).get("cached_tokens")
        )
        cost = None
        price = self.config.prices.get(model)
        with self.lock:
            if isinstance(inputs, int) and isinstance(outputs, int):
                self.tokens += inputs + outputs
                if price and (price.cached_per_million is None or cached is not None):
                    cached_inputs = cached if price.cached_per_million is not None else 0
                    cost = (
                        (inputs - cached_inputs) * price.input_per_million
                        + cached_inputs * (price.cached_per_million or 0)
                        + outputs * price.output_per_million
                    ) / 1_000_000
                    self.usd += cost
            else:
                self.missing_tokens = True
            self.missing_cost |= cost is None
        return {
            "middleware": "execution",
            "action": "usage",
            "model": model,
            "subagent_id": subagent_id,
            "input_tokens": inputs,
            "output_tokens": outputs,
            "cache_tokens": cached,
            "cost_usd": cost,
            "cost_source": "estimated" if cost is not None else "unknown",
        }


# Bound only around dispatch. asyncio.to_thread propagates the context to dispatch_batch.
current_budget: ContextVar[RunBudget | None] = ContextVar("current_budget", default=None)
