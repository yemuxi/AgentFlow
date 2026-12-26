"""Run-local reducer. Never persist free text, tool arguments, output or reasoning."""

import logging
import re
from datetime import datetime
from uuid import uuid4

from agentflow.events import AgentEvent

logger = logging.getLogger(__name__)


def label(value):
    return (
        value
        if isinstance(value, str)
        and re.fullmatch(r"(?!sk-|gh[pousr]_|github_pat_)[\w.:/-]{1,96}", value)
        else "unknown"
    )


class Trace:
    def __init__(self, cmd, model, strategy):
        self.owner = cmd.user_id
        self.start = None
        self.open = {}
        self.calls = []
        self.agents = {}
        self.spans = []
        first = (cmd.message or "").strip().split(" ", 1)[0]
        self.data = {
            "trace_id": uuid4().hex,
            "run_id": cmd.run_id,
            "thread_id": cmd.thread_id,
            "task_type": {"/github": "snapshot", "/deep": "repository", "/kb": "knowledge"}.get(
                first, "resume" if cmd.resume_payload else "chat"
            ),
            "strategy": strategy,
            "model": label(model),
            "route": "unknown",
            "complexity": "unknown",
            "first_token_ms": None,
            "retry_count": 0,
            "verification": None,
            "failure": None,
            "spans": self.spans,
            "agents": self.agents,
            "status": "running",
        }

    def observe(self, event: AgentEvent):
        try:
            self._reduce(event)
        except Exception:  # noqa: BLE001 - monitoring must not interrupt execution
            logger.warning("Dropped invalid trace event")

    def _reduce(self, event):
        d, kind, row = event.data, event.type.value, self.data
        if kind == "thinking":
            return
        if self.start is None:
            self.start = datetime.fromisoformat(event.timestamp)
            row["started_at"] = event.timestamp
        ms = round((datetime.fromisoformat(event.timestamp) - self.start).total_seconds() * 1000, 2)
        if kind == "token":
            if row["first_token_ms"] is None:
                row["first_token_ms"] = ms
            return
        agent = label(d.get("subagent_id") or "lead")
        if kind == "middleware_event":
            kind = d.get("action")
            if kind == "route":
                row.update(
                    route=label(d.get("route_type")), complexity=label(d.get("complexity_level"))
                )
            elif kind == "verification":
                row.update(
                    verification=d.get("passed") is True, retry_count=int(d.get("retry_count", 0))
                )
            elif kind != "usage":
                return
        span = {
            "span_id": event.id,
            "kind": kind,
            "agent_id": agent,
            "start_ms": ms,
            "end_ms": ms,
            "parent_span_id": self.open.get(agent, self.open.get("lead")),
        }
        if kind == "usage":
            span["model"] = label(d.get("model"))
            for key in ("input_tokens", "output_tokens", "cache_tokens", "cost_usd"):
                value = d.get(key)
                span[key] = value if isinstance(value, (int, float)) and 0 <= value < 1e15 else None
            span["cost_source"] = "estimated" if span["cost_usd"] is not None else "unknown"
            self.calls.append(span)
        elif kind == "run_started":
            self.open["lead"] = event.id
        elif kind == "subagent_update":
            self.agents[agent] = label(d.get("profile"))
            span.update(
                status=label(d.get("status")),
                profile=self.agents[agent],
                parent_agent_id="lead",
                task_id=agent,
            )
            if d.get("status") == "running":
                self.open[agent] = event.id
        elif kind in ("tool_start", "tool_end"):
            span.update(
                tool=label(d.get("tool_name")),
                tool_call_id=label(d.get("tool_call_id")),
                status="failed" if d.get("error") else "ok",
            )
        elif kind == "error":
            row["failure"] = label(d.get("failure_type", "engine_error"))
        elif kind == "done":
            status = label(d.get("status"))
            row.update(
                status=status,
                latency_ms=ms,
                model_calls=len(self.calls),
                agent_count=1 + len(self.agents),
                ended_at=event.timestamp,
            )
            if status != "completed" and not row["failure"]:
                row["failure"] = "verification" if status == "partial" else status
            for key in ("input_tokens", "output_tokens", "cache_tokens", "cost_usd"):
                values = [call[key] for call in self.calls]
                row[key] = sum(values) if values and None not in values else None
            row["cost_source"] = "estimated" if row["cost_usd"] is not None else "unknown"
            row["total_tokens"] = (
                None
                if None in (row["input_tokens"], row["output_tokens"])
                else (row["input_tokens"] + row["output_tokens"])
            )
        elif kind == "verification":
            span.update(passed=row["verification"], retry_count=row["retry_count"])
        elif kind == "route":
            span.update(route=row["route"], complexity=row["complexity"])
        # Pair durations using run-local identifiers, including concurrent tool calls.
        key = None
        if kind.startswith("tool_"):
            key = (agent, span["tool_call_id"])
        elif kind == "subagent_update" and span["status"] != "pending":
            key = ("agent", agent)
        if key:
            if kind == "tool_start" or span["status"] == "running":
                self.open[key] = span
            elif original := self.open.pop(key, None):
                original.update(end_ms=ms, status=span["status"])
                span["parent_span_id"] = original["span_id"]
        if len(self.spans) < 512:
            self.spans.append(span)
        else:
            row["truncated"] = True
