"""FastAPI Gateway application factory, lifespan management, and CORS configuration."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agentflow.config.settings import AgentFlowSettings, load_settings
from agentflow.engine.runner import EngineRuntime
from agentflow.gateway.routers import (
    artifacts_router,
    knowledge,
    platform_router,
    threads_router,
    traces,
)

logger = logging.getLogger(__name__)

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://localhost",
)


def _resolve_cors_origins() -> list[str]:
    """Parse comma-separated `AGENTFLOW_CORS_ORIGINS` env var or return safe local defaults."""
    raw = os.getenv("AGENTFLOW_CORS_ORIGINS", "").strip()
    if not raw:
        return list(DEFAULT_CORS_ORIGINS)
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


def create_app(
    settings: AgentFlowSettings | None = None,
    runtime: EngineRuntime | None = None,
) -> FastAPI:
    """Create and configure the AgentFlow FastAPI Gateway application.

    Parameters
    ----------
    settings:
        Optional pre-loaded `AgentFlowSettings`. When omitted (and `runtime` is omitted),
        settings are loaded via `load_settings()` during application lifespan startup.
    runtime:
        Optional pre-constructed `EngineRuntime` (ideal for isolated pytest fixtures).
        When injected, `create_app` does not stop the runtime on shutdown.
    """
    owns_runtime = runtime is None

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        active_runtime = runtime
        if active_runtime is None:
            resolved_settings = settings or load_settings()
            active_runtime = EngineRuntime(resolved_settings)
        else:
            resolved_settings = settings or active_runtime.settings

        fastapi_app.state.settings = resolved_settings
        fastapi_app.state.runtime = active_runtime

        start_worker = resolved_settings.mode == "embedded"
        logger.info(
            "Starting AgentFlow Gateway (mode=%s, start_worker=%s, sandbox=%s, checkpointer=%s)",
            resolved_settings.mode,
            start_worker,
            resolved_settings.sandbox.mode,
            resolved_settings.persistence.checkpointer_backend,
        )
        await active_runtime.start(start_worker=start_worker)
        try:
            yield
        finally:
            if owns_runtime:
                logger.info("Stopping AgentFlow runtime owned by Gateway")
                await active_runtime.stop()

    fastapi_app = FastAPI(
        title="AgentFlow Gateway API",
        version="0.1.0",
        description=(
            "FastAPI Gateway & SSE streaming plane for AgentFlow — "
            "a LangGraph multi-agent collaborative task execution platform."
        ),
        lifespan=lifespan,
    )

    if runtime is not None:
        fastapi_app.state.runtime = runtime
        fastapi_app.state.settings = settings or runtime.settings
    elif settings is not None:
        fastapi_app.state.settings = settings

    cors_origins = _resolve_cors_origins()
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials="*" not in cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    fastapi_app.include_router(knowledge.router)
    fastapi_app.include_router(traces.router)
    fastapi_app.include_router(platform_router)
    fastapi_app.include_router(threads_router)
    fastapi_app.include_router(artifacts_router)

    return fastapi_app


# Module-level ASGI app entrypoint for `uvicorn agentflow.gateway.app:app`
app = create_app()
