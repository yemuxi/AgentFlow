"""Canonical event & command schemas shared across Engine, EventBus, Gateway, and Frontend."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class EventType(str, Enum):
    RUN_STARTED = "run_started"
    TOKEN = "token"
    THINKING = "thinking"
    PLAN_UPDATE = "plan_update"
    TOOL_START = "tool_start"
    TOOL_END = "tool_end"
    SUBAGENT_UPDATE = "subagent_update"
    MIDDLEWARE_EVENT = "middleware_event"
    CLARIFICATION_REQUIRED = "clarification_required"
    ARTIFACT_CREATED = "artifact_created"
    MEMORY_UPDATED = "memory_updated"
    DONE = "done"
    ERROR = "error"


class AgentEvent(BaseModel):
    """Structured real-time execution event emitted by the Engine and streamed over SSE."""

    id: str = Field(default_factory=lambda: uuid4().hex)
    thread_id: str
    run_id: str
    type: EventType
    data: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )

    def to_sse_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "event": self.type.value,
            "data": self.model_dump_json(),
        }


class EngineCommandType(str, Enum):
    START_RUN = "start_run"
    RESUME_RUN = "resume_run"
    CANCEL_RUN = "cancel_run"


class EngineCommand(BaseModel):
    """Command dispatched from FastAPI Gateway to Agent Execution Engine via EventBus."""

    command_id: str = Field(default_factory=lambda: uuid4().hex)
    type: EngineCommandType
    thread_id: str
    run_id: str
    user_id: str = "default"
    message: str | None = None
    resume_payload: Any = None
    model_profile: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
