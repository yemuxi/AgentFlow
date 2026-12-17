"""Platform management routes: health, models, long-term memory, skills, and MCP servers."""

from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query, status

from agentflow.config.settings import ModelProfile
from agentflow.gateway.deps import RuntimeDep
from agentflow.gateway.schemas import (
    CreateMemoryRequest,
    DeleteResponse,
    HealthResponse,
    MCPServersResponse,
    MemoriesResponse,
    ModelProfileInfo,
    ModelsResponse,
    SkillInfo,
    SkillsReloadResponse,
    SkillsResponse,
    ToggleSkillRequest,
)
from agentflow.models import factory as model_factory
from agentflow.persistence.memory_store import MemoryItem
from agentflow.skills.registry import SkillMetadata

router = APIRouter(prefix="/api", tags=["platform"])

_LOCAL_MODEL_HOSTS: frozenset[str] = frozenset(
    {"localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama"}
)


def _is_local_url(base_url: str | None) -> bool:
    """Check whether a model base_url points to a local inference endpoint."""
    shared_helper = getattr(model_factory, "is_local_model_url", None)
    if callable(shared_helper):
        return bool(shared_helper(base_url))
    if not base_url:
        return False
    host = (urlparse(base_url).hostname or "").lower()
    return host in _LOCAL_MODEL_HOSTS


def _is_profile_available(name: str, profile: ModelProfile) -> bool:
    """Determine whether a configured model profile can be invoked in the current environment."""
    if profile.provider == "mock":
        return True
    if name.lower() == "ollama":
        return True
    if _is_local_url(profile.base_url):
        return True
    return bool(profile.resolve_api_key())


def _to_skill_info(meta: SkillMetadata) -> SkillInfo:
    """Map internal SkillMetadata (`source_path`) to frontend SkillInfo (`path`)."""
    return SkillInfo(
        name=meta.name,
        description=meta.description,
        tags=list(meta.tags),
        enabled=meta.enabled,
        path=meta.source_path,
    )


@router.get("/health", response_model=HealthResponse)
async def get_health(runtime: RuntimeDep) -> HealthResponse:
    """Return gateway health and active execution topology."""
    settings = runtime.settings
    return HealthResponse(
        status="ok",
        mode=settings.mode,
        sandbox_mode=settings.sandbox.mode,
        checkpointer=settings.persistence.checkpointer_backend,
        default_model_profile=settings.models.default_profile,
    )


@router.get("/models", response_model=ModelsResponse)
async def list_models(runtime: RuntimeDep) -> ModelsResponse:
    """Return configured LLM profiles and whether credentials/local endpoints are available."""
    models_cfg = runtime.settings.models
    profiles = [
        ModelProfileInfo(
            name=name,
            provider=profile.provider,
            model=profile.model,
            available=_is_profile_available(name, profile),
        )
        for name, profile in models_cfg.profiles.items()
    ]
    return ModelsResponse(
        default_profile=models_cfg.default_profile,
        profiles=profiles,
    )


@router.get("/memories", response_model=MemoriesResponse)
async def list_memories(
    runtime: RuntimeDep,
    user_id: str = Query(default="default", min_length=1, max_length=128),
    limit: int = Query(default=100, ge=1, le=500),
) -> MemoriesResponse:
    """List persisted long-term memories for a user."""
    items = await runtime.memory_store.list_memories(user_id=user_id, limit=limit)
    return MemoriesResponse(memories=items)


@router.post("/memories", response_model=MemoryItem, status_code=status.HTTP_200_OK)
async def create_or_update_memory(
    body: CreateMemoryRequest,
    runtime: RuntimeDep,
) -> MemoryItem:
    """Create or upsert a long-term memory entry deduplicated by `(user_id, category, key)`."""
    try:
        return await runtime.memory_store.upsert_memory(
            user_id=body.user_id,
            category=body.category,
            key=body.key,
            content=body.content,
            confidence=body.confidence,
            source_thread_id=body.source_thread_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.delete("/memories/{memory_id}", response_model=DeleteResponse)
async def delete_memory(
    memory_id: str,
    runtime: RuntimeDep,
) -> DeleteResponse:
    """Delete a long-term memory entry by ID."""
    deleted = await runtime.memory_store.delete_memory(memory_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Memory '{memory_id}' not found",
        )
    return DeleteResponse(deleted=True)


@router.get("/skills", response_model=SkillsResponse)
async def list_skills(runtime: RuntimeDep) -> SkillsResponse:
    """List all discovered skills from configured skill directories."""
    skills = [_to_skill_info(meta) for meta in runtime.skills_registry.list_skills()]
    return SkillsResponse(skills=skills)


@router.post("/skills/{name}/toggle", response_model=SkillInfo)
async def toggle_skill(
    name: str,
    body: ToggleSkillRequest,
    runtime: RuntimeDep,
) -> SkillInfo:
    """Enable or disable a registered skill by name."""
    try:
        updated = runtime.skills_registry.toggle_skill(name, body.enabled)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Skill '{name}' not found",
        ) from exc
    return _to_skill_info(updated)


@router.post("/skills/reload", response_model=SkillsReloadResponse)
async def reload_skills(runtime: RuntimeDep) -> SkillsReloadResponse:
    """Rescan skill directories and return the refreshed catalog."""
    runtime.skills_registry.reload()
    skills = [_to_skill_info(meta) for meta in runtime.skills_registry.list_skills()]
    return SkillsReloadResponse(reloaded=len(skills), skills=skills)


@router.get("/mcp/servers", response_model=MCPServersResponse)
async def list_mcp_servers(runtime: RuntimeDep) -> MCPServersResponse:
    """Return runtime status and discovered tool names for all configured MCP servers."""
    return MCPServersResponse(servers=runtime.mcp_manager.list_servers())


@router.post("/mcp/reload", response_model=MCPServersResponse)
async def reload_mcp_servers(runtime: RuntimeDep) -> MCPServersResponse:
    """Reload MCP configuration, reconnect enabled servers, and return updated status."""
    servers = await runtime.mcp_manager.reload()
    return MCPServersResponse(servers=servers)
