"""FastAPI route modules for the AgentFlow Gateway."""

from __future__ import annotations

from agentflow.gateway.routers.artifacts import router as artifacts_router
from agentflow.gateway.routers.platform import router as platform_router
from agentflow.gateway.routers.threads import router as threads_router

__all__ = ["artifacts_router", "platform_router", "threads_router"]
