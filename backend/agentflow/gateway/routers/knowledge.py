"""Knowledge management for trusted local workspaces. Owner labels are not authentication."""

from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel

from agentflow.gateway.deps import RuntimeDep
from agentflow.rag.loaders import MAX_BYTES
from agentflow.rag.store import IndexStore

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


class CreateBase(BaseModel):
    name: str


@contextmanager
def scoped(runtime, user_id):
    try:
        yield IndexStore(runtime.settings, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Unknown resource") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("")
def bases(runtime: RuntimeDep, user_id: str = "default"):
    with scoped(runtime, user_id) as store:
        return {"bases": store.list()}


@router.post("")
def create(payload: CreateBase, runtime: RuntimeDep, user_id: str = "default"):
    with scoped(runtime, user_id) as store:
        return {"base_id": store.create(payload.name)}


@router.delete("/{base_id}")
def delete(base_id: str, runtime: RuntimeDep, user_id: str = "default"):
    with scoped(runtime, user_id) as store:
        store.delete(base_id)
        return {"deleted": True}


@router.post("/{base_id}/documents")
def upload(base_id: str, file: UploadFile, runtime: RuntimeDep, user_id: str = "default"):
    if file.size and file.size > MAX_BYTES:
        raise HTTPException(413, "Upload exceeds 2 MiB")
    with scoped(runtime, user_id) as store:
        return store.upload(base_id, file.filename or "", file.file.read(MAX_BYTES + 1))


@router.get("/{base_id}/source", response_class=PlainTextResponse)
def source(base_id: str, name: str, runtime: RuntimeDep, user_id: str = "default"):
    with scoped(runtime, user_id) as store:
        return PlainTextResponse(
            store.source(base_id, name), headers={"X-Content-Type-Options": "nosniff"}
        )


@router.get("/{base_id}/search")
def search(
    base_id: str,
    q: str,
    runtime: RuntimeDep,
    user_id: str = "default",
    k: int = Query(5, ge=1, le=20),
    mode: Literal["hybrid", "dense", "bm25"] = "hybrid",
    rerank: bool = False,
    name: str | None = None,
    symbol: str | None = None,
):
    with scoped(runtime, user_id) as store:
        return store.search(base_id, q, k, mode, rerank, name, symbol)


@router.get("/{base_id}/report")
def report(
    base_id: str,
    runtime: RuntimeDep,
    format: Literal["md", "html"] = "md",
    user_id: str = "default",
):
    from agentflow.github.report import as_html

    with scoped(runtime, user_id) as store:
        body = store.report(base_id)
        return Response(
            as_html(body) if format == "html" else body,
            media_type="text/html" if format == "html" else "text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="analysis.{format}"',
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            },
        )
