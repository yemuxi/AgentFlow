"""History for the same trusted workspace as the threads API."""

from fastapi import APIRouter, Query

from agentflow.gateway.deps import RuntimeDep

router = APIRouter(prefix="/api/traces", tags=["observability"])


@router.get("")
async def recent(
    runtime: RuntimeDep, user_id: str = "default", limit: int = Query(100, ge=1, le=500)
):
    return {"runs": await runtime.traces.recent(user_id, limit)}
