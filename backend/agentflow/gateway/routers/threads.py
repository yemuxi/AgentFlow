"""Thread lifecycle, execution control, checkpoints, and SSE streaming routes."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from sse_starlette.sse import EventSourceResponse

from agentflow.bus.base import EventBus
from agentflow.engine.runner import EngineRuntime
from agentflow.gateway.deps import RuntimeDep
from agentflow.gateway.schemas import (
    CancelRunResponse,
    CheckpointInfo,
    CheckpointsResponse,
    CreateThreadRequest,
    DeleteResponse,
    ResumeRunRequest,
    RunStartResponse,
    StartRunRequest,
    ThreadDetailResponse,
    ThreadsListResponse,
)
from agentflow.persistence.thread_store import ThreadRecord
from agentflow.sandbox.base import SandboxSecurityError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/threads", tags=["threads"])


async def _require_thread(runtime: EngineRuntime, thread_id: str) -> ThreadRecord:
    thread = await runtime.thread_store.get_thread(thread_id)
    if thread is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Thread '{thread_id}' not found",
        )
    return thread


def _require_bus(runtime: EngineRuntime) -> EventBus:
    bus = getattr(runtime, "bus", None)
    if bus is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AgentFlow event bus is not initialized",
        )
    return bus


@router.get("", response_model=ThreadsListResponse)
async def list_threads(
    runtime: RuntimeDep,
    user_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ThreadsListResponse:
    """List threads ordered by most recently updated first."""
    threads = await runtime.thread_store.list_threads(
        user_id=user_id,
        limit=limit,
        offset=offset,
    )
    return ThreadsListResponse(threads=threads)


@router.post("", response_model=ThreadRecord, status_code=status.HTTP_201_CREATED)
async def create_thread(
    runtime: RuntimeDep,
    body: CreateThreadRequest | None = None,
) -> ThreadRecord:
    """Create a new conversation thread."""
    payload = body or CreateThreadRequest()
    title = payload.title or "New Conversation"
    return await runtime.thread_store.create_thread(
        user_id=payload.user_id,
        title=title,
    )


@router.get("/{thread_id}", response_model=ThreadDetailResponse)
async def get_thread_detail(
    thread_id: str,
    runtime: RuntimeDep,
) -> ThreadDetailResponse:
    """Return thread metadata, LangGraph state snapshot, and buffered recent events."""
    bus = _require_bus(runtime)
    thread = await _require_thread(runtime, thread_id)
    snapshot = await runtime.get_thread_snapshot(thread_id)
    recent_events = await bus.get_recent_events(thread_id)
    return ThreadDetailResponse(
        thread=thread,
        messages=list(snapshot.get("messages") or []),
        plan=list(snapshot.get("plan") or []),
        pending_clarification=snapshot.get("pending_clarification"),
        recent_events=recent_events,
    )


@router.delete("/{thread_id}", response_model=DeleteResponse)
async def delete_thread(
    thread_id: str,
    runtime: RuntimeDep,
) -> DeleteResponse:
    """Cancel active runs, delete thread metadata, and clean up its sandbox directory."""
    await _require_thread(runtime, thread_id)

    try:
        await runtime.cancel_run(thread_id)
    except Exception:
        logger.warning(
            "Failed to cancel active run before deleting thread '%s'",
            thread_id,
            exc_info=True,
        )

    subagent_manager = getattr(runtime, "subagent_manager", None)
    clear_thread = getattr(subagent_manager, "clear_thread", None)
    if callable(clear_thread):
        try:
            clear_thread(thread_id)
        except Exception:
            logger.warning(
                "Failed to clear subagent state before deleting thread '%s'",
                thread_id,
                exc_info=True,
            )

    deleted = await runtime.thread_store.delete_thread(thread_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Thread '{thread_id}' not found",
        )

    try:
        await asyncio.to_thread(runtime.sandbox.cleanup_thread, thread_id)
    except SandboxSecurityError:
        logger.debug("Skipping sandbox cleanup for non-standard thread_id '%s'", thread_id)
    except Exception:
        logger.warning(
            "Failed to clean up sandbox directory for thread '%s'",
            thread_id,
            exc_info=True,
        )
    return DeleteResponse(deleted=True)


@router.post(
    "/{thread_id}/runs",
    response_model=RunStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_run(
    thread_id: str,
    body: StartRunRequest,
    runtime: RuntimeDep,
) -> RunStartResponse:
    """Submit a new user message turn to the Agent Execution Engine."""
    await _require_thread(runtime, thread_id)

    if body.model_profile is not None and body.model_profile not in runtime.settings.models.profiles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown model profile '{body.model_profile}'",
        )

    run_id = await runtime.submit_run(
        thread_id=thread_id,
        message=body.message,
        user_id=body.user_id,
        model_profile=body.model_profile,
    )
    return RunStartResponse(run_id=run_id, thread_id=thread_id, status="accepted")


@router.post(
    "/{thread_id}/resume",
    response_model=RunStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def resume_run(
    thread_id: str,
    body: ResumeRunRequest,
    runtime: RuntimeDep,
) -> RunStartResponse:
    """Resume an interrupted Human-in-the-Loop clarification thread."""
    thread = await _require_thread(runtime, thread_id)

    if body.model_profile is not None and body.model_profile not in runtime.settings.models.profiles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown model profile '{body.model_profile}'",
        )

    is_interrupted = thread.status == "interrupted"
    if not is_interrupted:
        snapshot = await runtime.get_thread_snapshot(thread_id)
        is_interrupted = snapshot.get("pending_clarification") is not None
    if not is_interrupted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Thread '{thread_id}' is not paused waiting for clarification",
        )

    resume_kwargs: dict[str, Any] = {
        "user_id": body.user_id,
        "run_id": body.run_id,
    }
    if "model_profile" in inspect.signature(runtime.submit_resume).parameters:
        resume_kwargs["model_profile"] = body.model_profile

    run_id = await runtime.submit_resume(
        thread_id=thread_id,
        answer=body.answer,
        **resume_kwargs,
    )
    return RunStartResponse(run_id=run_id, thread_id=thread_id, status="resumed")


@router.post("/{thread_id}/cancel", response_model=CancelRunResponse)
async def cancel_run(
    thread_id: str,
    runtime: RuntimeDep,
) -> CancelRunResponse:
    """Request cancellation of the currently active run on a thread."""
    await _require_thread(runtime, thread_id)
    cancelled = await runtime.cancel_run(thread_id)
    return CancelRunResponse(cancelled=bool(cancelled))


@router.get("/{thread_id}/checkpoints", response_model=CheckpointsResponse)
async def list_checkpoints(
    thread_id: str,
    runtime: RuntimeDep,
    limit: int = Query(default=20, ge=1, le=200),
) -> CheckpointsResponse:
    """Return persisted LangGraph checkpoints for a thread (newest first)."""
    await _require_thread(runtime, thread_id)
    raw_items = await runtime.checkpointer_manager.list_checkpoints(thread_id, limit=limit)
    checkpoints: list[CheckpointInfo] = []
    for item in raw_items:
        raw_step = item.get("step")
        step_val = int(raw_step) if isinstance(raw_step, int) else 0
        checkpoints.append(
            CheckpointInfo(
                checkpoint_id=str(item.get("checkpoint_id") or ""),
                parent_checkpoint_id=item.get("parent_checkpoint_id"),
                step=step_val,
                source=item.get("source"),
                created_at=str(item.get("created_at") or ""),
                next=[str(n) for n in (item.get("next") or [])],
                interrupted=bool(item.get("interrupted", False)),
            )
        )
    return CheckpointsResponse(checkpoints=checkpoints)


@router.get("/{thread_id}/stream")
async def stream_thread_events(
    thread_id: str,
    request: Request,
    runtime: RuntimeDep,
    replay: bool = Query(default=False),
) -> EventSourceResponse:
    """Stream real-time `AgentEvent` updates over Server-Sent Events (SSE)."""
    bus = _require_bus(runtime)
    await _require_thread(runtime, thread_id)

    async def event_generator() -> AsyncIterator[dict[str, str]]:
        subscription = bus.subscribe_events(thread_id, replay_history=replay)
        try:
            async for event in subscription:
                if await request.is_disconnected():
                    break
                yield event.to_sse_dict()
        except asyncio.CancelledError:
            logger.debug("SSE stream cancelled for thread '%s'", thread_id)
            raise
        finally:
            aclose = getattr(subscription, "aclose", None)
            if callable(aclose):
                try:
                    await aclose()
                except Exception:
                    logger.debug(
                        "Error closing SSE subscription for thread '%s'",
                        thread_id,
                        exc_info=True,
                    )

    return EventSourceResponse(
        event_generator(),
        ping=15,
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
