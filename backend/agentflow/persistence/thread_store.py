"""Durable async thread metadata store (SQLite default, PostgreSQL optional)."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Self
from uuid import uuid4

import aiosqlite
from pydantic import BaseModel, Field, field_validator

from agentflow.config.settings import AgentFlowSettings, PersistenceConfig

logger = logging.getLogger(__name__)

ThreadStatus = Literal["idle", "running", "interrupted", "completed", "cancelled", "error"]


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _resolve_sqlite_path(
    persistence: PersistenceConfig,
    sqlite_path: str | Path | None,
) -> str:
    if sqlite_path is not None:
        raw = str(sqlite_path)
        return raw if raw == ":memory:" else str(Path(raw))
    if persistence.sqlite_path == ":memory:":
        return ":memory:"
    return str(persistence.resolved_sqlite_path())


def _validate_thread_id(thread_id: str) -> str:
    cleaned = thread_id.strip()
    if not cleaned:
        raise ValueError("thread_id must be a non-empty string.")
    return cleaned


class ThreadRecord(BaseModel):
    """Durable metadata record describing a conversation thread."""

    thread_id: str = Field(..., min_length=1)
    user_id: str = "default"
    title: str = "New Conversation"
    status: ThreadStatus = "idle"
    created_at: str = Field(default_factory=_utc_now_iso)
    updated_at: str = Field(default_factory=_utc_now_iso)
    message_count: int = Field(default=0, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("thread_id")
    @classmethod
    def _check_non_empty_thread_id(cls, value: str) -> str:
        return _validate_thread_id(value)


class ThreadStore:
    """Async metadata store for conversation threads (SQLite / PostgreSQL)."""

    def __init__(
        self,
        settings: AgentFlowSettings | PersistenceConfig | None = None,
        *,
        backend: Literal["sqlite", "postgres"] | None = None,
        sqlite_path: str | Path | None = None,
        postgres_dsn: str | None = None,
    ) -> None:
        if isinstance(settings, AgentFlowSettings):
            persistence = settings.persistence
        elif isinstance(settings, PersistenceConfig):
            persistence = settings
        else:
            persistence = PersistenceConfig()

        self._backend: Literal["sqlite", "postgres"] = backend or persistence.checkpointer_backend
        self._sqlite_path: str = _resolve_sqlite_path(persistence, sqlite_path)
        self._postgres_dsn: str = postgres_dsn or persistence.postgres_dsn

        self._init_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._initialized: bool = False
        self._sqlite_conn: aiosqlite.Connection | None = None
        self._pg_pool: Any = None

    @property
    def active_backend(self) -> Literal["sqlite", "postgres"]:
        return self._backend

    async def initialize(self) -> None:
        """Open backend connection and ensure schema tables/indexes exist."""
        async with self._init_lock:
            if self._initialized:
                return

            if self._backend == "postgres":
                await self._open_postgres()
            elif self._backend == "sqlite":
                await self._open_sqlite()
            else:
                raise ValueError(f"Unsupported thread store backend: {self._backend!r}")

            self._initialized = True

    async def _open_sqlite(self) -> None:
        if self._sqlite_path != ":memory:":
            Path(self._sqlite_path).parent.mkdir(parents=True, exist_ok=True)

        conn = await aiosqlite.connect(self._sqlite_path)
        try:
            conn.row_factory = aiosqlite.Row
            # Always configure busy_timeout FIRST before WAL switch or DDL
            await conn.execute("PRAGMA busy_timeout=5000;")
            if self._sqlite_path != ":memory:":
                await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA synchronous=NORMAL;")
            await conn.execute("PRAGMA foreign_keys=ON;")
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agentflow_threads (
                    thread_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'idle',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    message_count INTEGER NOT NULL DEFAULT 0,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            await conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_agentflow_threads_user_updated
                ON agentflow_threads (user_id, updated_at DESC)
                """
            )
            await conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_agentflow_threads_updated
                ON agentflow_threads (updated_at DESC)
                """
            )
            await conn.commit()
        except Exception:
            await conn.close()
            raise

        self._sqlite_conn = conn

    async def _open_postgres(self) -> None:
        try:
            import psycopg  # noqa: F401
            from psycopg.rows import dict_row
            from psycopg_pool import AsyncConnectionPool
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL ThreadStore requires optional dependencies: "
                "`pip install 'agentflow[postgres]'` (psycopg, psycopg_pool)."
            ) from exc

        pool = AsyncConnectionPool(
            conninfo=self._postgres_dsn,
            max_size=10,
            kwargs={"autocommit": True, "row_factory": dict_row},
            open=False,
        )
        try:
            await pool.open()
            async with pool.connection() as conn:
                await conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agentflow_threads (
                        thread_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        title TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'idle',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        message_count INTEGER NOT NULL DEFAULT 0,
                        metadata_json TEXT NOT NULL DEFAULT '{}'
                    )
                    """
                )
                await conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_agentflow_threads_user_updated
                    ON agentflow_threads (user_id, updated_at DESC)
                    """
                )
                await conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_agentflow_threads_updated
                    ON agentflow_threads (updated_at DESC)
                    """
                )
        except Exception:
            await pool.close()
            raise

        self._pg_pool = pool

    async def _ensure_initialized(self) -> None:
        if not self._initialized:
            await self.initialize()

    @staticmethod
    def _row_to_record(row: Any) -> ThreadRecord:
        raw_meta = row["metadata_json"]
        try:
            metadata = json.loads(raw_meta) if raw_meta else {}
        except (TypeError, json.JSONDecodeError):
            metadata = {}
        if not isinstance(metadata, dict):
            metadata = {}
        return ThreadRecord(
            thread_id=row["thread_id"],
            user_id=row["user_id"],
            title=row["title"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=int(row["message_count"]),
            metadata=metadata,
        )

    async def create_thread(
        self,
        thread_id: str | None = None,
        *,
        user_id: str = "default",
        title: str = "New Conversation",
        status: ThreadStatus = "idle",
        message_count: int = 0,
        metadata: dict[str, Any] | None = None,
    ) -> ThreadRecord:
        """Create and persist a new thread record."""
        resolved_id = uuid4().hex if thread_id is None else _validate_thread_id(thread_id)
        await self._ensure_initialized()

        now = _utc_now_iso()
        record = ThreadRecord(
            thread_id=resolved_id,
            user_id=user_id,
            title=title,
            status=status,
            created_at=now,
            updated_at=now,
            message_count=max(0, int(message_count)),
            metadata=dict(metadata) if metadata else {},
        )
        metadata_json = json.dumps(record.metadata, ensure_ascii=False)

        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with self._pg_pool.connection() as conn, conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO agentflow_threads (
                        thread_id, user_id, title, status,
                        created_at, updated_at, message_count, metadata_json
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        record.thread_id,
                        record.user_id,
                        record.title,
                        record.status,
                        record.created_at,
                        record.updated_at,
                        record.message_count,
                        metadata_json,
                    ),
                )
            return record

        async with self._write_lock:
            assert self._sqlite_conn is not None
            try:
                async with self._sqlite_conn.execute(
                    """
                    INSERT INTO agentflow_threads (
                        thread_id, user_id, title, status,
                        created_at, updated_at, message_count, metadata_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.thread_id,
                        record.user_id,
                        record.title,
                        record.status,
                        record.created_at,
                        record.updated_at,
                        record.message_count,
                        metadata_json,
                    ),
                ):
                    pass
                await self._sqlite_conn.commit()
            except Exception:
                await self._sqlite_conn.rollback()
                raise
        return record

    async def get_or_create_thread(
        self,
        thread_id: str,
        *,
        user_id: str = "default",
        title: str = "New Conversation",
        status: ThreadStatus = "idle",
        metadata: dict[str, Any] | None = None,
    ) -> ThreadRecord:
        """Atomically return an existing thread record or create one if absent."""
        resolved_id = _validate_thread_id(thread_id)
        await self._ensure_initialized()

        now = _utc_now_iso()
        candidate = ThreadRecord(
            thread_id=resolved_id,
            user_id=user_id,
            title=title,
            status=status,
            created_at=now,
            updated_at=now,
            message_count=0,
            metadata=dict(metadata) if metadata else {},
        )
        metadata_json = json.dumps(candidate.metadata, ensure_ascii=False)

        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with (
                self._pg_pool.connection() as conn,
                conn.transaction(),
                conn.cursor() as cur,
            ):
                await cur.execute(
                    """
                    INSERT INTO agentflow_threads (
                        thread_id, user_id, title, status,
                        created_at, updated_at, message_count, metadata_json
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (thread_id) DO NOTHING
                    """,
                    (
                        candidate.thread_id,
                        candidate.user_id,
                        candidate.title,
                        candidate.status,
                        candidate.created_at,
                        candidate.updated_at,
                        candidate.message_count,
                        metadata_json,
                    ),
                )
                await cur.execute(
                    "SELECT * FROM agentflow_threads WHERE thread_id = %s",
                    (resolved_id,),
                )
                row = await cur.fetchone()
            assert row is not None
            return self._row_to_record(row)

        async with self._write_lock:
            assert self._sqlite_conn is not None
            try:
                async with self._sqlite_conn.execute(
                    """
                    INSERT INTO agentflow_threads (
                        thread_id, user_id, title, status,
                        created_at, updated_at, message_count, metadata_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (thread_id) DO NOTHING
                    """,
                    (
                        candidate.thread_id,
                        candidate.user_id,
                        candidate.title,
                        candidate.status,
                        candidate.created_at,
                        candidate.updated_at,
                        candidate.message_count,
                        metadata_json,
                    ),
                ):
                    pass
                await self._sqlite_conn.commit()
            except Exception:
                await self._sqlite_conn.rollback()
                raise

            async with self._sqlite_conn.execute(
                "SELECT * FROM agentflow_threads WHERE thread_id = ?",
                (resolved_id,),
            ) as cursor:
                row = await cursor.fetchone()
            assert row is not None
            return self._row_to_record(row)

    async def get_thread(self, thread_id: str) -> ThreadRecord | None:
        """Fetch a single thread by ID, returning None if not found."""
        await self._ensure_initialized()
        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with self._pg_pool.connection() as conn, conn.cursor() as cur:
                await cur.execute(
                    "SELECT * FROM agentflow_threads WHERE thread_id = %s",
                    (thread_id,),
                )
                row = await cur.fetchone()
        else:
            assert self._sqlite_conn is not None
            async with self._sqlite_conn.execute(
                "SELECT * FROM agentflow_threads WHERE thread_id = ?",
                (thread_id,),
            ) as cursor:
                row = await cursor.fetchone()

        return self._row_to_record(row) if row is not None else None

    async def list_threads(
        self,
        user_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ThreadRecord]:
        """List threads ordered by most recently updated first."""
        await self._ensure_initialized()
        limit = max(1, int(limit))
        offset = max(0, int(offset))

        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with self._pg_pool.connection() as conn, conn.cursor() as cur:
                if user_id is not None:
                    await cur.execute(
                        """
                        SELECT * FROM agentflow_threads
                        WHERE user_id = %s
                        ORDER BY updated_at DESC
                        LIMIT %s OFFSET %s
                        """,
                        (user_id, limit, offset),
                    )
                else:
                    await cur.execute(
                        """
                        SELECT * FROM agentflow_threads
                        ORDER BY updated_at DESC
                        LIMIT %s OFFSET %s
                        """,
                        (limit, offset),
                    )
                rows = await cur.fetchall()
        else:
            assert self._sqlite_conn is not None
            if user_id is not None:
                sql = (
                    "SELECT * FROM agentflow_threads WHERE user_id = ? "
                    "ORDER BY updated_at DESC LIMIT ? OFFSET ?"
                )
                params: tuple[Any, ...] = (user_id, limit, offset)
            else:
                sql = (
                    "SELECT * FROM agentflow_threads "
                    "ORDER BY updated_at DESC LIMIT ? OFFSET ?"
                )
                params = (limit, offset)
            async with self._sqlite_conn.execute(sql, params) as cursor:
                rows = await cursor.fetchall()

        return [self._row_to_record(row) for row in rows]

    @staticmethod
    def _compute_updated_record(
        existing: ThreadRecord,
        *,
        title: str | None,
        status: ThreadStatus | None,
        message_count: int | None,
        increment_messages: int,
        metadata: dict[str, Any] | None,
        merge_metadata: bool,
    ) -> ThreadRecord:
        new_title = title if title is not None else existing.title
        new_status: ThreadStatus = status if status is not None else existing.status
        if message_count is not None:
            new_count = max(0, int(message_count))
        else:
            new_count = max(0, existing.message_count + int(increment_messages))

        if metadata is not None:
            new_metadata = {**existing.metadata, **metadata} if merge_metadata else dict(metadata)
        else:
            new_metadata = dict(existing.metadata)

        return ThreadRecord(
            thread_id=existing.thread_id,
            user_id=existing.user_id,
            title=new_title,
            status=new_status,
            created_at=existing.created_at,
            updated_at=_utc_now_iso(),
            message_count=new_count,
            metadata=new_metadata,
        )

    async def update_thread(
        self,
        thread_id: str,
        *,
        title: str | None = None,
        status: ThreadStatus | None = None,
        message_count: int | None = None,
        increment_messages: int = 0,
        metadata: dict[str, Any] | None = None,
        merge_metadata: bool = True,
    ) -> ThreadRecord | None:
        """Update mutable fields on an existing thread and refresh `updated_at`."""
        await self._ensure_initialized()

        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with (
                self._pg_pool.connection() as conn,
                conn.transaction(),
                conn.cursor() as cur,
            ):
                await cur.execute(
                    "SELECT * FROM agentflow_threads WHERE thread_id = %s FOR UPDATE",
                    (thread_id,),
                )
                row = await cur.fetchone()
                if row is None:
                    return None
                existing = self._row_to_record(row)
                updated = self._compute_updated_record(
                    existing,
                    title=title,
                    status=status,
                    message_count=message_count,
                    increment_messages=increment_messages,
                    metadata=metadata,
                    merge_metadata=merge_metadata,
                )
                metadata_json = json.dumps(updated.metadata, ensure_ascii=False)
                await cur.execute(
                    """
                    UPDATE agentflow_threads
                    SET title = %s,
                        status = %s,
                        updated_at = %s,
                        message_count = %s,
                        metadata_json = %s
                    WHERE thread_id = %s
                    """,
                    (
                        updated.title,
                        updated.status,
                        updated.updated_at,
                        updated.message_count,
                        metadata_json,
                        thread_id,
                    ),
                )
            return updated

        async with self._write_lock:
            assert self._sqlite_conn is not None
            async with self._sqlite_conn.execute(
                "SELECT * FROM agentflow_threads WHERE thread_id = ?",
                (thread_id,),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                return None

            existing = self._row_to_record(row)
            updated = self._compute_updated_record(
                existing,
                title=title,
                status=status,
                message_count=message_count,
                increment_messages=increment_messages,
                metadata=metadata,
                merge_metadata=merge_metadata,
            )
            metadata_json = json.dumps(updated.metadata, ensure_ascii=False)

            try:
                async with self._sqlite_conn.execute(
                    """
                    UPDATE agentflow_threads
                    SET title = ?,
                        status = ?,
                        updated_at = ?,
                        message_count = ?,
                        metadata_json = ?
                    WHERE thread_id = ?
                    """,
                    (
                        updated.title,
                        updated.status,
                        updated.updated_at,
                        updated.message_count,
                        metadata_json,
                        thread_id,
                    ),
                ):
                    pass
                await self._sqlite_conn.commit()
            except Exception:
                await self._sqlite_conn.rollback()
                raise
            return updated

    async def delete_thread(self, thread_id: str) -> bool:
        """Delete a thread metadata record. Returns True if a row was removed."""
        await self._ensure_initialized()

        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with self._pg_pool.connection() as conn, conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM agentflow_threads WHERE thread_id = %s",
                    (thread_id,),
                )
                return bool(cur.rowcount and cur.rowcount > 0)

        async with self._write_lock:
            assert self._sqlite_conn is not None
            try:
                async with self._sqlite_conn.execute(
                    "DELETE FROM agentflow_threads WHERE thread_id = ?",
                    (thread_id,),
                ) as cursor:
                    deleted = bool(cursor.rowcount and cursor.rowcount > 0)
                await self._sqlite_conn.commit()
                return deleted
            except Exception:
                await self._sqlite_conn.rollback()
                raise

    async def close(self) -> None:
        """Close underlying database connection or pool cleanly."""
        async with self._init_lock, self._write_lock:
            self._initialized = False
            if self._sqlite_conn is not None:
                try:
                    await self._sqlite_conn.close()
                finally:
                    self._sqlite_conn = None
            if self._pg_pool is not None:
                try:
                    await self._pg_pool.close()
                finally:
                    self._pg_pool = None

    async def __aenter__(self) -> Self:
        await self.initialize()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()
