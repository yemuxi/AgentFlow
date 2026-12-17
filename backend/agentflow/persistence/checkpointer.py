"""Async LangGraph Checkpointer lifecycle manager (SQLite & PostgreSQL)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Self

import aiosqlite
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from agentflow.config.settings import AgentFlowSettings, PersistenceConfig

logger = logging.getLogger(__name__)


def _resolve_sqlite_path(
    persistence: PersistenceConfig,
    sqlite_path: str | Path | None,
) -> str:
    if sqlite_path is not None:
        raw = str(sqlite_path)
        if raw == ":memory:":
            return raw
        return str(Path(raw))
    if persistence.sqlite_path == ":memory:":
        return ":memory:"
    return str(persistence.resolved_sqlite_path())


def _extract_next_nodes(cp_tuple: Any) -> list[str]:
    """Best-effort extraction of pending next node names from a CheckpointTuple."""
    direct_next = getattr(cp_tuple, "next", None)
    if isinstance(direct_next, (list, tuple)):
        return [str(n) for n in direct_next]

    metadata = getattr(cp_tuple, "metadata", None) or {}
    if isinstance(metadata, dict):
        meta_next = metadata.get("next")
        if isinstance(meta_next, (list, tuple)):
            return [str(n) for n in meta_next]

    next_nodes: list[str] = []
    checkpoint = getattr(cp_tuple, "checkpoint", None) or {}
    if isinstance(checkpoint, dict):
        channel_values = checkpoint.get("channel_values") or {}
        if isinstance(channel_values, dict):
            for key in channel_values:
                if isinstance(key, str) and key.startswith("branch:to:"):
                    node = key.split("branch:to:", 1)[1]
                    if node and node not in next_nodes:
                        next_nodes.append(node)

    pending_writes = getattr(cp_tuple, "pending_writes", None) or []
    for item in pending_writes:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            channel = str(item[1])
            if channel.startswith("branch:to:"):
                node = channel.split("branch:to:", 1)[1]
                if node and node not in next_nodes:
                    next_nodes.append(node)

    return next_nodes


def _is_interrupted(cp_tuple: Any) -> bool:
    """Return True if a CheckpointTuple carries pending LangGraph interrupt writes."""
    pending_writes = getattr(cp_tuple, "pending_writes", None) or []
    for item in pending_writes:
        if isinstance(item, (list, tuple)) and len(item) >= 2 and str(item[1]) == "__interrupt__":
            return True

    direct_interrupts = getattr(cp_tuple, "interrupts", None)
    if direct_interrupts:
        return True

    checkpoint = getattr(cp_tuple, "checkpoint", None) or {}
    if isinstance(checkpoint, dict):
        channel_values = checkpoint.get("channel_values") or {}
        if isinstance(channel_values, dict) and channel_values.get("__interrupt__"):
            return True

    return False


class CheckpointerManager:
    """Async lifecycle wrapper around LangGraph checkpointers (SQLite or PostgreSQL)."""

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

        self._lock = asyncio.Lock()
        self._saver: BaseCheckpointSaver | None = None
        self._sqlite_conn: aiosqlite.Connection | None = None
        self._pg_pool: Any = None

    @property
    def backend(self) -> Literal["sqlite", "postgres"]:
        return self._backend

    @property
    def sqlite_path(self) -> str:
        return self._sqlite_path

    @property
    def is_open(self) -> bool:
        return self._saver is not None

    @property
    def saver(self) -> BaseCheckpointSaver:
        if self._saver is None:
            raise RuntimeError(
                "CheckpointerManager is not open. Call `await manager.open()` "
                "or use `async with CheckpointerManager(...)` first."
            )
        return self._saver

    async def open(self) -> BaseCheckpointSaver:
        """Open underlying database connection/pool and initialize checkpointer schema."""
        async with self._lock:
            if self._saver is not None:
                return self._saver

            if self._backend == "sqlite":
                await self._open_sqlite()
            elif self._backend == "postgres":
                await self._open_postgres()
            else:
                raise ValueError(f"Unsupported checkpointer backend: {self._backend!r}")

            assert self._saver is not None
            return self._saver

    async def _open_sqlite(self) -> None:
        if self._sqlite_path != ":memory:":
            Path(self._sqlite_path).parent.mkdir(parents=True, exist_ok=True)

        conn = await aiosqlite.connect(self._sqlite_path)
        try:
            # Compatibility shim for aiosqlite >=0.22 where Connection.is_alive was removed
            if not hasattr(conn, "is_alive"):

                def _conn_is_alive(c: aiosqlite.Connection = conn) -> bool:
                    thread = getattr(c, "_thread", None)
                    if thread is not None and hasattr(thread, "is_alive"):
                        return bool(thread.is_alive()) and bool(getattr(c, "_running", False))
                    return bool(getattr(c, "_running", False))

                conn.is_alive = _conn_is_alive  # type: ignore[attr-defined]

            # Always configure busy_timeout FIRST before WAL switch or DDL
            await conn.execute("PRAGMA busy_timeout=5000;")
            if self._sqlite_path != ":memory:":
                await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA synchronous=NORMAL;")
            await conn.execute("PRAGMA foreign_keys=ON;")
            await conn.commit()

            saver = AsyncSqliteSaver(conn)
            await saver.setup()
        except Exception:
            await conn.close()
            raise

        self._sqlite_conn = conn
        self._saver = saver
        logger.info("Opened SQLite checkpointer at %s (WAL enabled)", self._sqlite_path)

    async def _open_postgres(self) -> None:
        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
            from psycopg.rows import dict_row
            from psycopg_pool import AsyncConnectionPool
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL checkpointer requires optional dependencies: "
                "`pip install 'agentflow[postgres]'` "
                "(langgraph-checkpoint-postgres, psycopg, psycopg_pool)."
            ) from exc

        pool = AsyncConnectionPool(
            conninfo=self._postgres_dsn,
            max_size=20,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
            open=False,
        )
        try:
            await pool.open()
            saver = AsyncPostgresSaver(pool)
            await saver.setup()
        except Exception:
            await pool.close()
            raise

        self._pg_pool = pool
        self._saver = saver
        logger.info("Opened PostgreSQL checkpointer pool")

    async def close(self) -> None:
        """Close underlying database connection or pool cleanly."""
        async with self._lock:
            self._saver = None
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

    async def list_checkpoints(self, thread_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """List recent checkpoints for a thread (newest first)."""
        saver = self.saver
        clamped_limit = max(1, int(limit))
        config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}
        results: list[dict[str, Any]] = []

        async for cp_tuple in saver.alist(config, limit=clamped_limit):
            cp_config = getattr(cp_tuple, "config", None) or {}
            configurable = cp_config.get("configurable", {}) if isinstance(cp_config, dict) else {}
            checkpoint = getattr(cp_tuple, "checkpoint", None) or {}
            metadata = getattr(cp_tuple, "metadata", None) or {}
            parent_config = getattr(cp_tuple, "parent_config", None) or {}
            parent_configurable = (
                parent_config.get("configurable", {}) if isinstance(parent_config, dict) else {}
            )

            checkpoint_id = configurable.get("checkpoint_id") or (
                checkpoint.get("id") if isinstance(checkpoint, dict) else None
            )
            step = metadata.get("step") if isinstance(metadata, dict) else None
            source = metadata.get("source") if isinstance(metadata, dict) else None
            created_at = checkpoint.get("ts") if isinstance(checkpoint, dict) else None

            results.append(
                {
                    "checkpoint_id": checkpoint_id,
                    "parent_checkpoint_id": parent_configurable.get("checkpoint_id"),
                    "step": step,
                    "source": source,
                    "created_at": created_at,
                    "next": _extract_next_nodes(cp_tuple),
                    "interrupted": _is_interrupted(cp_tuple),
                }
            )
        return results

    async def __aenter__(self) -> Self:
        await self.open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()
