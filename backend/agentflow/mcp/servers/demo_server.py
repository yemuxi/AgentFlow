"""Built-in zero-key demo stdio MCP server for AgentFlow.

Run directly via:
    python -m agentflow.mcp.servers.demo_server
"""

from __future__ import annotations

import math
import statistics
from datetime import UTC, datetime
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:  # pragma: no cover - mcp 1.x compatibility
    from mcp.server.fastmcp import FastMCP  # type: ignore[import-not-found,no-redef]

mcp = FastMCP("agentflow-demo")

_PLATFORM_DOCS: dict[str, str] = {
    "architecture": (
        "AgentFlow uses a decoupled Gateway + Execution Engine architecture connected via an "
        "EventBus (InMemoryEventBus in embedded mode, Redis Streams in distributed mode). "
        "The FastAPI Gateway exposes REST + SSE endpoints while LangGraph orchestrates "
        "the Lead Agent, Subagents, Middlewares, Sandbox, Skills, and MCP tools."
    ),
    "sandbox": (
        "AgentFlow provides isolated thread-scoped execution via LocalSandbox and DockerSandbox. "
        "All file paths are mapped through VirtualPathMapper onto /mnt/workspace, /mnt/uploads, "
        "and /mnt/outputs with strict thread_id validation, path traversal blocking, and symlink "
        "escape prevention. Files written under /mnt/outputs emit artifact_created events."
    ),
    "mcp": (
        "AgentFlow integrates the official Model Context Protocol (MCP) SDK through MCPManager. "
        "Configured stdio, SSE, and streamable HTTP servers are dynamically discovered and "
        "exposed as LangChain StructuredTools named mcp__<server>__<tool> with per-server error isolation."
    ),
    "skills": (
        "SkillsRegistry implements progressive disclosure: only compact skill metadata (name, "
        "description, tags) is injected into the Lead Agent system prompt. Full SKILL.md "
        "instructions are loaded on demand via the load_skill tool to preserve context tokens."
    ),
    "subagents": (
        "The Lead Agent dispatches specialized subagents (researcher, analyst, coder) in parallel "
        "using a bounded ThreadPoolExecutor with per-subagent timeouts, step limits, and real-time "
        "subagent_update SSE streaming."
    ),
    "middleware": (
        "AgentFlow runs a composable middleware chain around every LLM turn: context compression, "
        "sliding-window loop detection, dynamic planning, human-in-the-loop clarification via "
        "LangGraph interrupt(), and long-term memory injection."
    ),
    "persistence": (
        "Conversation checkpoints are persisted via LangGraph SQLite (default) or PostgreSQL "
        "checkpointers so interrupted clarification flows and multi-turn threads resume seamlessly."
    ),
}


@mcp.tool()
def calculate_stats(numbers: list[float]) -> dict[str, Any]:
    """Calculate descriptive statistics (count, mean, median, min, max, stdev) for a list of numbers."""
    if not numbers:
        return {"error": "numbers must contain at least one numeric value"}

    values: list[float] = []
    for raw in numbers:
        val = float(raw)
        if not math.isfinite(val):
            return {"error": "numbers must contain only finite numeric values (NaN/Inf rejected)"}
        values.append(val)

    return {
        "count": len(values),
        "mean": round(statistics.mean(values), 6),
        "median": round(statistics.median(values), 6),
        "min": min(values),
        "max": max(values),
        "stdev": round(statistics.stdev(values), 6) if len(values) >= 2 else 0.0,
    }


@mcp.tool()
def get_utc_time() -> str:
    """Return the current UTC date and time in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


@mcp.tool()
def lookup_platform_docs(topic: str) -> str:
    """Look up built-in AgentFlow architecture documentation by topic keyword."""
    query = topic.strip().lower()
    if not query:
        topics = ", ".join(sorted(_PLATFORM_DOCS))
        return f"Available AgentFlow documentation topics: {topics}"

    if query in _PLATFORM_DOCS:
        return f"[{query}] {_PLATFORM_DOCS[query]}"

    matches = [
        f"[{key}] {doc}"
        for key, doc in _PLATFORM_DOCS.items()
        if query in key or query in doc.lower()
    ]
    if matches:
        return "\n\n".join(matches)

    topics = ", ".join(sorted(_PLATFORM_DOCS))
    return (
        f"No exact match found for '{topic}'. "
        f"Available AgentFlow documentation topics: {topics}"
    )


def main() -> None:
    """Entrypoint for running the demo MCP server over stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
