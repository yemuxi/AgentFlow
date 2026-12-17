"""FastAPI dependency providers for the AgentFlow Gateway."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from agentflow.engine.runner import EngineRuntime


def get_runtime(request: Request) -> EngineRuntime:
    """Resolve the active EngineRuntime instance attached to `app.state`."""
    runtime: EngineRuntime | None = getattr(request.app.state, "runtime", None)
    if runtime is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AgentFlow runtime is not initialized",
        )
    return runtime


RuntimeDep = Annotated[EngineRuntime, Depends(get_runtime)]
