"""Pydantic v2 request and response schemas for the AgentFlow FastAPI Gateway."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agentflow.events import AgentEvent
from agentflow.mcp.manager import MCPServerStatus
from agentflow.persistence.memory_store import MemoryCategory, MemoryItem
from agentflow.persistence.thread_store import ThreadRecord
from agentflow.sandbox.base import FileEntry

# ---------------------------------------------------------------------------
# Platform: Health & Models
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    """Gateway health and active runtime topology metadata."""

    status: str = "ok"
    mode: str
    sandbox_mode: str
    checkpointer: str
    default_model_profile: str


class ModelProfileInfo(BaseModel):
    """Public summary of a configured LLM profile and its readiness."""

    name: str
    provider: str
    model: str
    available: bool


class ModelsResponse(BaseModel):
    """List of available LLM profiles and the active default profile."""

    default_profile: str
    profiles: list[ModelProfileInfo] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Threads, Runs, Resume, Cancel, Checkpoints
# ---------------------------------------------------------------------------


class CreateThreadRequest(BaseModel):
    """Request payload for creating a new conversation thread."""

    title: str | None = Field(default=None, max_length=200)
    user_id: str = Field(default="default", min_length=1, max_length=128)

    @field_validator("user_id")
    @classmethod
    def _strip_user_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("user_id must not be blank")
        return cleaned

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ThreadsListResponse(BaseModel):
    """List of threads ordered by most recently updated."""

    threads: list[ThreadRecord] = Field(default_factory=list)


class PlanStep(BaseModel):
    """Single task step in the Lead Agent's execution plan."""

    model_config = ConfigDict(extra="allow")

    id: str
    title: str
    status: str = "pending"


class ClarificationPayload(BaseModel):
    """Pending Human-in-the-Loop clarification request returned on interrupted threads."""

    model_config = ConfigDict(extra="allow")

    question: str
    options: list[str] = Field(default_factory=list)
    run_id: str | None = None


class ThreadDetailResponse(BaseModel):
    """Full thread snapshot combining durable metadata, LangGraph state, and recent events."""

    thread: ThreadRecord
    messages: list[dict[str, Any]] = Field(default_factory=list)
    plan: list[dict[str, Any]] = Field(default_factory=list)
    pending_clarification: dict[str, Any] | None = None
    recent_events: list[AgentEvent] = Field(default_factory=list)


class DeleteResponse(BaseModel):
    """Standard deletion confirmation payload."""

    deleted: bool


class StartRunRequest(BaseModel):
    """Request payload for submitting a new user turn to a thread."""

    message: str = Field(..., min_length=1, max_length=100_000)
    user_id: str = Field(default="default", min_length=1, max_length=128)
    model_profile: str | None = None

    @field_validator("message")
    @classmethod
    def _validate_non_empty_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("message must not be empty or whitespace")
        return cleaned

    @field_validator("user_id")
    @classmethod
    def _validate_user_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("user_id must not be blank")
        return cleaned


class ResumeRunRequest(BaseModel):
    """Request payload for resuming an interrupted thread after clarification."""

    answer: str = Field(..., min_length=1, max_length=50_000)
    user_id: str = Field(default="default", min_length=1, max_length=128)
    run_id: str | None = None
    model_profile: str | None = None

    @field_validator("answer")
    @classmethod
    def _validate_non_empty_answer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("answer must not be empty or whitespace")
        return cleaned

    @field_validator("user_id")
    @classmethod
    def _validate_user_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("user_id must not be blank")
        return cleaned


class RunStartResponse(BaseModel):
    """Acknowledgement returned when a run or resume command is accepted."""

    run_id: str
    thread_id: str
    status: str


class CancelRunResponse(BaseModel):
    """Response returned when cancelling an active thread run."""

    cancelled: bool


class CheckpointInfo(BaseModel):
    """Summary of a single persisted LangGraph checkpoint."""

    checkpoint_id: str
    parent_checkpoint_id: str | None = None
    step: int = 0
    source: str | None = None
    created_at: str = ""
    next: list[str] = Field(default_factory=list)
    interrupted: bool = False


class CheckpointsResponse(BaseModel):
    """Checkpoint history list for a thread."""

    checkpoints: list[CheckpointInfo] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Artifacts & Uploads
# ---------------------------------------------------------------------------


class ArtifactsResponse(BaseModel):
    """Listing of files across the three isolated virtual sandbox roots."""

    uploads: list[FileEntry] = Field(default_factory=list)
    outputs: list[FileEntry] = Field(default_factory=list)
    workspace: list[FileEntry] = Field(default_factory=list)


class UploadResponse(BaseModel):
    """Metadata of an uploaded file stored in `/mnt/uploads`."""

    name: str
    virtual_path: str
    size: int


# ---------------------------------------------------------------------------
# Long-Term Memory
# ---------------------------------------------------------------------------


class CreateMemoryRequest(BaseModel):
    """Request payload for creating or updating a long-term memory entry."""

    user_id: str = Field(default="default", min_length=1, max_length=128)
    category: MemoryCategory
    key: str = Field(..., min_length=1, max_length=256)
    content: str = Field(..., min_length=1, max_length=10_000)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    source_thread_id: str | None = None

    @field_validator("user_id", "key", "content")
    @classmethod
    def _strip_required_fields(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned


class MemoriesResponse(BaseModel):
    """List of long-term user memories."""

    memories: list[MemoryItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Skills & MCP Servers
# ---------------------------------------------------------------------------


class SkillInfo(BaseModel):
    """Frontend-facing skill descriptor (`path` maps from `SkillMetadata.source_path`)."""

    name: str
    description: str
    tags: list[str] = Field(default_factory=list)
    enabled: bool
    path: str


class SkillsResponse(BaseModel):
    """List of registered skills."""

    skills: list[SkillInfo] = Field(default_factory=list)


class ToggleSkillRequest(BaseModel):
    """Request payload for enabling or disabling a skill."""

    enabled: bool


class SkillsReloadResponse(BaseModel):
    """Result of reloading skills from configured directories."""

    reloaded: int
    skills: list[SkillInfo] = Field(default_factory=list)


class MCPServersResponse(BaseModel):
    """Runtime status of all configured MCP servers."""

    servers: list[MCPServerStatus] = Field(default_factory=list)
