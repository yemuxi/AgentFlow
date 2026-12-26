"""LangGraph state schema for the AgentFlow Lead Agent execution graph."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    """Persistent state tracked across LangGraph checkpoints for a conversation thread."""

    messages: Annotated[list[BaseMessage], add_messages]
    route: dict[str, Any]
    verification: dict[str, Any]
    thread_id: str
    user_id: str
    run_id: str
    model_profile: str | None
    plan: list[dict[str, Any]]
    loaded_skills: list[str]
    artifacts: list[str]
    loop_history: list[str]
    compression_count: int
    context_summary: str
    compressed_until_index: int
    pending_clarification: dict[str, Any] | None
