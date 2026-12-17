"""Schema/stub tool for human-in-the-loop clarification.

ClarificationMiddleware in `agentflow.engine.middleware.clarification` is the single
owner of invoking LangGraph `interrupt(payload)` when the Lead Agent emits an
`ask_clarification` tool call. This tool provides the structured schema for LLM tool
calling and returns a structured JSON marker if invoked directly outside the middleware.
"""

from __future__ import annotations

import json

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field


class _AskClarificationInput(BaseModel):
    question: str = Field(
        description="Clear, concise question asking the user to clarify requirements or preferences."
    )
    options: list[str] | None = Field(
        default=None,
        description="Optional list of 2-5 suggested choices the user can pick from directly.",
    )


def build_clarification_tool() -> BaseTool:
    """Build the `ask_clarification(question, options)` schema tool.

    Execution interruption and resumption are owned exclusively by ClarificationMiddleware.
    """

    def _ask_clarification(question: str, options: list[str] | None = None) -> str:
        payload = {
            "type": "clarification_required",
            "question": question,
            "options": list(options) if options else [],
        }
        return json.dumps(payload, ensure_ascii=False)

    return StructuredTool.from_function(
        func=_ask_clarification,
        name="ask_clarification",
        description=(
            "Pause execution and ask the user a clarifying question (with optional quick-select "
            "choices) when requirements are ambiguous. Execution resumes automatically once the user replies."
        ),
        args_schema=_AskClarificationInput,
    )
