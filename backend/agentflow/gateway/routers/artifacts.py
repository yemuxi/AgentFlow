"""Thread-scoped sandbox artifact listing, secure file uploads, and XSS-safe downloads."""

from __future__ import annotations

import asyncio
import mimetypes
import re
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import Annotated, BinaryIO
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse

from agentflow.engine.runner import EngineRuntime
from agentflow.gateway.deps import RuntimeDep
from agentflow.gateway.schemas import ArtifactsResponse, UploadResponse
from agentflow.sandbox.base import (
    VIRTUAL_OUTPUTS,
    VIRTUAL_UPLOADS,
    VIRTUAL_WORKSPACE,
    FileEntry,
    SandboxSecurityError,
)

router = APIRouter(prefix="/api/threads", tags=["artifacts"])

MAX_UPLOAD_BYTES: int = 20 * 1024 * 1024  # 20 MiB
_UPLOAD_CHUNK_SIZE: int = 64 * 1024  # 64 KiB
_DOWNLOAD_CHUNK_SIZE: int = 64 * 1024  # 64 KiB

# Reject control chars, Windows-illegal filename chars, and path/shell metacharacters
_UNSAFE_FILENAME_CHARS_RE = re.compile(r'[\x00-\x1f\x7f<>:"|?*]')

# Strict allowlist for inline browser previews; all active/scriptable formats (e.g. .html/.svg/.js)
# are forced to `attachment` to prevent stored XSS.
_SAFE_INLINE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".md",
        ".markdown",
        ".txt",
        ".log",
        ".json",
        ".csv",
        ".tsv",
        ".yaml",
        ".yml",
        ".toml",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".pdf",
    }
)

_MEDIA_TYPE_OVERRIDES: dict[str, str] = {
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".yaml": "text/yaml; charset=utf-8",
    ".yml": "text/yaml; charset=utf-8",
    ".toml": "text/plain; charset=utf-8",
    ".py": "text/x-python; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
    ".js": "application/javascript; charset=utf-8",
}


async def _require_thread(runtime: EngineRuntime, thread_id: str) -> None:
    thread = await runtime.thread_store.get_thread(thread_id)
    if thread is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Thread '{thread_id}' not found",
        )


def _sanitize_upload_filename(raw_filename: str | None) -> str:
    """Extract a safe basename and reject traversal, empty names, and unsafe characters."""
    if not raw_filename or not raw_filename.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a non-empty filename",
        )
    if "\x00" in raw_filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename must not contain NUL bytes",
        )

    stripped = raw_filename.strip()
    parts = re.split(r"[/\\]+", stripped)
    if any(part == ".." for part in parts) or stripped.startswith(("/", "\\")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename: path traversal is forbidden",
        )

    basename = parts[-1].strip()
    if not basename or basename in {".", ".."}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename",
        )
    if len(basename) > 200:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename exceeds maximum length of 200 characters",
        )
    if _UNSAFE_FILENAME_CHARS_RE.search(basename):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename contains unsafe characters",
        )
    return basename


def _guess_media_type(filename: str) -> str:
    ext = PurePosixPath(filename).suffix.lower()
    if ext in _MEDIA_TYPE_OVERRIDES:
        return _MEDIA_TYPE_OVERRIDES[ext]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _build_content_disposition(filename: str) -> str:
    """Return `inline` for safe previewable formats and `attachment` for active/scriptable types."""
    ext = PurePosixPath(filename).suffix.lower()
    disposition = "inline" if ext in _SAFE_INLINE_EXTENSIONS else "attachment"

    # ASCII fallback + RFC 5987 UTF-8 filename* for international filenames
    ascii_fallback = re.sub(r"[^A-Za-z0-9._-]", "_", filename) or "artifact"
    encoded_utf8 = quote(filename, safe="")
    return f'{disposition}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_utf8}'


def _iter_file_chunks(handle: BinaryIO, chunk_size: int = _DOWNLOAD_CHUNK_SIZE) -> Iterator[bytes]:
    """Stream an open binary file handle in bounded chunks and always close it."""
    try:
        while chunk := handle.read(chunk_size):
            yield chunk
    finally:
        handle.close()


def _safe_list_virtual_dir(
    runtime: EngineRuntime,
    thread_id: str,
    virtual_dir: str,
) -> list[FileEntry]:
    try:
        return runtime.sandbox.list_dir(thread_id, virtual_dir)
    except FileNotFoundError:
        return []


@router.get("/{thread_id}/artifacts", response_model=ArtifactsResponse)
async def list_thread_artifacts(
    thread_id: str,
    runtime: RuntimeDep,
) -> ArtifactsResponse:
    """List files in `/mnt/uploads`, `/mnt/outputs`, and `/mnt/workspace` for a thread."""
    try:
        thread_root = runtime.sandbox.mapper.thread_root(thread_id)
    except SandboxSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if not thread_root.exists():
        return ArtifactsResponse(uploads=[], outputs=[], workspace=[])

    try:
        uploads, outputs, workspace = await asyncio.gather(
            asyncio.to_thread(_safe_list_virtual_dir, runtime, thread_id, VIRTUAL_UPLOADS),
            asyncio.to_thread(_safe_list_virtual_dir, runtime, thread_id, VIRTUAL_OUTPUTS),
            asyncio.to_thread(_safe_list_virtual_dir, runtime, thread_id, VIRTUAL_WORKSPACE),
        )
    except SandboxSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return ArtifactsResponse(uploads=uploads, outputs=outputs, workspace=workspace)


@router.post(
    "/{thread_id}/uploads",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_thread_file(
    thread_id: str,
    file: Annotated[UploadFile, File(...)],
    runtime: RuntimeDep,
) -> UploadResponse:
    """Upload a file into the thread's `/mnt/uploads` sandbox directory."""
    try:
        runtime.sandbox.mapper.validate_thread_id(thread_id)
    except SandboxSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    await _require_thread(runtime, thread_id)

    safe_name = _sanitize_upload_filename(file.filename)
    candidate_vpath = f"{VIRTUAL_UPLOADS}/{safe_name}"

    try:
        normalized_vpath = runtime.sandbox.mapper.normalize_virtual_path(candidate_vpath)
    except SandboxSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    chunks: list[bytes] = []
    total_size = 0
    try:
        while True:
            chunk = await file.read(_UPLOAD_CHUNK_SIZE)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=(
                        "File exceeds maximum allowed upload size of "
                        f"{MAX_UPLOAD_BYTES // (1024 * 1024)} MiB"
                    ),
                )
            chunks.append(chunk)
    finally:
        await file.close()

    payload = b"".join(chunks)
    try:
        saved_vpath = await asyncio.to_thread(
            runtime.sandbox.write_bytes,
            thread_id,
            normalized_vpath,
            payload,
        )
    except SandboxSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return UploadResponse(
        name=safe_name,
        virtual_path=saved_vpath,
        size=len(payload),
    )


@router.get("/{thread_id}/artifacts/content")
async def get_artifact_content(
    thread_id: str,
    runtime: RuntimeDep,
    path: str = Query(..., min_length=1, description="Sandbox virtual path under /mnt/..."),
) -> Response:
    """Stream or download a sandbox file with traversal protection and XSS-safe headers."""
    mapper = getattr(runtime.sandbox, "mapper", None)
    if mapper is not None:
        try:
            mapper.validate_thread_id(thread_id)
        except SandboxSecurityError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    await _require_thread(runtime, thread_id)

    if mapper is not None:
        try:
            normalized_vpath = mapper.normalize_virtual_path(path)
            host_path = mapper.to_host_path(
                thread_id,
                normalized_vpath,
                ensure_dirs=False,
            )
        except SandboxSecurityError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        if not host_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Artifact not found: {path}",
            )
        if host_path.is_dir():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Path is a directory, not a file: {path}",
            )

        try:
            file_size = host_path.stat().st_size
            file_handle = host_path.open("rb")
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Artifact not found: {path}",
            ) from exc
        except IsADirectoryError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Path is a directory, not a file: {path}",
            ) from exc

        filename = PurePosixPath(normalized_vpath).name or "artifact"
        media_type = _guess_media_type(filename)
        content_disposition = _build_content_disposition(filename)
        return StreamingResponse(
            _iter_file_chunks(file_handle),
            media_type=media_type,
            headers={
                "Content-Disposition": content_disposition,
                "Content-Length": str(file_size),
                "X-Content-Type-Options": "nosniff",
            },
        )

    # Fallback for custom SandboxProvider implementations without a host VirtualPathMapper
    try:
        content = await asyncio.to_thread(runtime.sandbox.read_bytes, thread_id, path)
    except SandboxSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Artifact not found: {path}",
        ) from exc
    except IsADirectoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Path is a directory, not a file: {path}",
        ) from exc

    filename = PurePosixPath(path).name or "artifact"
    media_type = _guess_media_type(filename)
    content_disposition = _build_content_disposition(filename)
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": content_disposition,
            "X-Content-Type-Options": "nosniff",
        },
    )
