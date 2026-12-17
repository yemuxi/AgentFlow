"""Durable async long-term memory store (SQLite/PostgreSQL + optional Redis cache)."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Self
from uuid import uuid4

import aiosqlite
from pydantic import BaseModel, Field, field_validator

from agentflow.config.settings import AgentFlowSettings, PersistenceConfig

logger = logging.getLogger(__name__)

MemoryCategory = Literal["profile", "preference", "fact"]
VALID_MEMORY_CATEGORIES: frozenset[str] = frozenset({"profile", "preference", "fact"})

_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_+#.-]{2,}")
_CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_iso_timestamp(value: str) -> float:
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp()
    except (ValueError, TypeError):
        return 0.0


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


def _tokenize_text(text: str) -> set[str]:
    """Extract lowercase ASCII tokens and CJK terms/bigrams for bilingual relevance matching."""
    lowered = text.lower().strip()
    if not lowered:
        return set()

    tokens: set[str] = set(_ASCII_TOKEN_RE.findall(lowered))
    for seq in _CJK_SEQ_RE.findall(lowered):
        if len(seq) == 1:
            tokens.add(seq)
        else:
            tokens.add(seq)
            for idx in range(len(seq) - 1):
                tokens.add(seq[idx : idx + 2])
    return tokens


def _keyword_score(item: MemoryItem, query_tokens: set[str], raw_query_lower: str) -> float:
    if not query_tokens and not raw_query_lower:
        return 0.0

    searchable = f"{item.key} {item.content}".lower()
    item_tokens = _tokenize_text(searchable)

    score = 0.0
    if query_tokens:
        hits = sum(1 for tok in query_tokens if tok in item_tokens or tok in searchable)
        score = hits / len(query_tokens)

    key_lower = item.key.strip().lower()
    if (len(raw_query_lower) >= 3 and raw_query_lower in searchable) or (
        key_lower and key_lower in raw_query_lower
    ):
        score += 0.25

    return min(score, 1.25)


def _recency_score(updated_at: str, now_ts: float) -> float:
    ts = _parse_iso_timestamp(updated_at)
    if ts <= 0.0:
        return 0.0
    age_days = max(0.0, (now_ts - ts) / 86400.0)
    return 1.0 / (1.0 + age_days / 7.0)


def _validate_prepared_item(candidate: MemoryItem) -> tuple[str, str, str, str, str, float]:
    """Pre-validate a MemoryItem before executing any database writes."""
    user_id = candidate.user_id.strip()
    if not user_id:
        raise ValueError("MemoryItem `user_id` must be a non-empty string.")
    if candidate.category not in VALID_MEMORY_CATEGORIES:
        raise ValueError(f"Invalid memory category: {candidate.category!r}")
    clean_key = candidate.key.strip()
    clean_content = candidate.content.strip()
    if not clean_key or not clean_content:
        raise ValueError("MemoryItem `key` and `content` must be non-empty strings.")
    confidence = float(candidate.confidence)
    if not math.isfinite(confidence):
        raise ValueError(f"MemoryItem `confidence` must be finite, got {candidate.confidence!r}.")
    if confidence < 0.0 or confidence > 1.0:
        raise ValueError(f"MemoryItem `confidence` must be in [0.0, 1.0], got {confidence!r}.")
    return (candidate.id, user_id, candidate.category, clean_key, clean_content, confidence)


class MemoryItem(BaseModel):
    """Structured long-term user memory persisted across threads."""

    id: str = Field(default_factory=lambda: uuid4().hex)
    user_id: str = "default"
    category: MemoryCategory
    key: str
    content: str
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    source_thread_id: str | None = None
    created_at: str = Field(default_factory=_utc_now_iso)
    updated_at: str = Field(default_factory=_utc_now_iso)

    @field_validator("confidence")
    @classmethod
    def _check_finite_confidence(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("confidence must be a finite float")
        return value


class MemoryStore:
    """Async long-term memory store with SQLite/PostgreSQL durability and optional Redis cache."""

    def __init__(
        self,
        settings: AgentFlowSettings | PersistenceConfig | None = None,
        *,
        backend: Literal["sqlite", "postgres"] | None = None,
        sqlite_path: str | Path | None = None,
        postgres_dsn: str | None = None,
        redis_enabled: bool | None = None,
        redis_url: str | None = None,
        redis_prefix: str | None = None,
        cache_ttl_seconds: int = 300,
    ) -> None:
        if isinstance(settings, AgentFlowSettings):
            persistence = settings.persistence
            default_redis_enabled = settings.redis.enabled
            default_redis_url = settings.redis.url
            default_redis_prefix = settings.redis.stream_prefix
        elif isinstance(settings, PersistenceConfig):
            persistence = settings
            default_redis_enabled = False
            default_redis_url = "redis://localhost:6379/0"
            default_redis_prefix = "agentflow"
        else:
            persistence = PersistenceConfig()
            default_redis_enabled = False
            default_redis_url = "redis://localhost:6379/0"
            default_redis_prefix = "agentflow"

        self._backend: Literal["sqlite", "postgres"] = backend or persistence.checkpointer_backend
        self._sqlite_path: str = _resolve_sqlite_path(persistence, sqlite_path)
        self._postgres_dsn: str = postgres_dsn or persistence.postgres_dsn

        self._redis_enabled: bool = (
            default_redis_enabled if redis_enabled is None else bool(redis_enabled)
        )
        self._redis_url: str = redis_url or default_redis_url
        self._redis_prefix: str = redis_prefix or default_redis_prefix
        self._cache_ttl_seconds: int = max(1, int(cache_ttl_seconds))

        self._init_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._initialized: bool = False
        self._sqlite_conn: aiosqlite.Connection | None = None
        self._pg_pool: Any = None
        self._redis_client: Any = None

    @property
    def active_backend(self) -> Literal["sqlite", "postgres"]:
        return self._backend

    @property
    def cache_enabled(self) -> bool:
        return self._redis_client is not None

    def _cache_key(self, user_id: str) -> str:
        return f"{self._redis_prefix}:memories:{user_id}"

    async def initialize(self) -> None:
        """Open primary database backend and optionally connect Redis read-through cache."""
        async with self._init_lock:
            if self._initialized:
                return

            if self._backend == "postgres":
                await self._open_postgres()
            elif self._backend == "sqlite":
                await self._open_sqlite()
            else:
                raise ValueError(f"Unsupported memory store backend: {self._backend!r}")

            if self._redis_enabled:
                await self._try_connect_redis()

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
                CREATE TABLE IF NOT EXISTS agentflow_memories (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 0.8,
                    source_thread_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (user_id, category, key)
                )
                """
            )
            await conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_agentflow_memories_user_updated
                ON agentflow_memories (user_id, updated_at DESC)
                """
            )
            await conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_agentflow_memories_user_cat_updated
                ON agentflow_memories (user_id, category, updated_at DESC)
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
                "PostgreSQL MemoryStore requires optional dependencies: "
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
                    CREATE TABLE IF NOT EXISTS agentflow_memories (
                        id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        category TEXT NOT NULL,
                        key TEXT NOT NULL,
                        content TEXT NOT NULL,
                        confidence DOUBLE PRECISION NOT NULL DEFAULT 0.8,
                        source_thread_id TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE (user_id, category, key)
                    )
                    """
                )
                await conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_agentflow_memories_user_updated
                    ON agentflow_memories (user_id, updated_at DESC)
                    """
                )
                await conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_agentflow_memories_user_cat_updated
                    ON agentflow_memories (user_id, category, updated_at DESC)
                    """
                )
        except Exception:
            await pool.close()
            raise

        self._pg_pool = pool

    async def _try_connect_redis(self) -> None:
        try:
            import redis.asyncio as aioredis
        except ImportError:
            logger.warning("Redis package not installed; MemoryStore cache disabled.")
            self._redis_client = None
            return

        client: Any = None
        try:
            client = aioredis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            await client.ping()
            self._redis_client = client
            logger.info("MemoryStore connected to Redis read-through cache")
        except Exception as exc:  # noqa: BLE001 - optional Redis cache must fail gracefully
            logger.warning(
                "Redis unavailable for MemoryStore cache (%s); continuing without cache.",
                exc,
            )
            if client is not None:
                try:
                    await client.aclose()
                except Exception as close_exc:  # noqa: BLE001 - best-effort Redis cleanup
                    logger.debug("Ignoring Redis close error during fallback: %s", close_exc)
            self._redis_client = None

    async def _ensure_initialized(self) -> None:
        if not self._initialized:
            await self.initialize()

    @staticmethod
    def _row_to_item(row: Any) -> MemoryItem:
        return MemoryItem(
            id=row["id"],
            user_id=row["user_id"],
            category=row["category"],
            key=row["key"],
            content=row["content"],
            confidence=float(row["confidence"]),
            source_thread_id=row["source_thread_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def _cache_get(self, user_id: str) -> list[MemoryItem] | None:
        if self._redis_client is None:
            return None
        try:
            raw = await self._redis_client.get(self._cache_key(user_id))
            if not raw:
                return None
            payload = json.loads(raw)
            if not isinstance(payload, list):
                return None
            return [MemoryItem.model_validate(entry) for entry in payload]
        except Exception as exc:  # noqa: BLE001 - optional Redis cache read fallback
            logger.warning("Redis cache read failed for user %s: %s", user_id, exc)
            return None

    async def _cache_set(self, user_id: str, items: list[MemoryItem]) -> None:
        if self._redis_client is None:
            return
        try:
            encoded = json.dumps(
                [item.model_dump(mode="json") for item in items],
                ensure_ascii=False,
            )
            await self._redis_client.set(
                self._cache_key(user_id),
                encoded,
                ex=self._cache_ttl_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - optional Redis cache write fallback
            logger.warning("Redis cache write failed for user %s: %s", user_id, exc)

    async def _cache_invalidate(self, user_id: str) -> None:
        if self._redis_client is None:
            return
        try:
            await self._redis_client.delete(self._cache_key(user_id))
        except Exception as exc:  # noqa: BLE001 - optional Redis cache invalidation fallback
            logger.warning("Redis cache invalidation failed for user %s: %s", user_id, exc)

    async def _fetch_user_memories_from_db(self, user_id: str) -> list[MemoryItem]:
        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with self._pg_pool.connection() as conn, conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT * FROM agentflow_memories
                    WHERE user_id = %s
                    ORDER BY updated_at DESC, created_at DESC
                    """,
                    (user_id,),
                )
                rows = await cur.fetchall()
        else:
            assert self._sqlite_conn is not None
            async with self._sqlite_conn.execute(
                """
                SELECT * FROM agentflow_memories
                WHERE user_id = ?
                ORDER BY updated_at DESC, created_at DESC
                """,
                (user_id,),
            ) as cursor:
                rows = await cursor.fetchall()
        return [self._row_to_item(row) for row in rows]

    async def _load_user_memories(self, user_id: str) -> list[MemoryItem]:
        cached = await self._cache_get(user_id)
        if cached is not None:
            return cached
        items = await self._fetch_user_memories_from_db(user_id)
        await self._cache_set(user_id, items)
        return items

    async def upsert_memory(
        self,
        item: MemoryItem | None = None,
        *,
        user_id: str | None = None,
        category: MemoryCategory | None = None,
        key: str | None = None,
        content: str | None = None,
        confidence: float = 0.8,
        source_thread_id: str | None = None,
    ) -> MemoryItem:
        """Insert or update a memory deduplicated by `(user_id, category, key)`."""
        if item is None:
            if user_id is None or category is None or key is None or content is None:
                raise ValueError(
                    "Provide either a `MemoryItem` or all of "
                    "`user_id`, `category`, `key`, `content`."
                )
            item = MemoryItem(
                user_id=user_id,
                category=category,
                key=key,
                content=content,
                confidence=confidence,
                source_thread_id=source_thread_id,
            )

        results = await self.upsert_memories([item])
        return results[0]

    async def upsert_memories(self, items: Sequence[MemoryItem]) -> list[MemoryItem]:
        """Atomically batch-upsert memories deduplicated by `(user_id, category, key)`."""
        if not items:
            return []

        # Pre-validate ALL items before touching the database so invalid batches fail atomically
        prepared: list[tuple[MemoryItem, str, str, str, str, str, float]] = []
        affected_users: set[str] = set()
        for candidate in items:
            item_id, uid, cat, clean_key, clean_content, conf = _validate_prepared_item(candidate)
            prepared.append((candidate, item_id, uid, cat, clean_key, clean_content, conf))
            affected_users.add(uid)

        await self._ensure_initialized()
        persisted: list[MemoryItem] = []

        try:
            if self._backend == "postgres":
                assert self._pg_pool is not None
                async with (
                    self._pg_pool.connection() as conn,
                    conn.transaction(),
                    conn.cursor() as cur,
                ):
                    for (
                        candidate,
                        item_id,
                        uid,
                        cat,
                        clean_key,
                        clean_content,
                        conf,
                    ) in prepared:
                        now = _utc_now_iso()
                        initial_created = candidate.created_at or now
                        initial_updated = candidate.updated_at or now
                        await cur.execute(
                            """
                            INSERT INTO agentflow_memories (
                                id, user_id, category, key, content,
                                confidence, source_thread_id, created_at, updated_at
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (user_id, category, key) DO UPDATE SET
                                content = EXCLUDED.content,
                                confidence = EXCLUDED.confidence,
                                source_thread_id = COALESCE(
                                    EXCLUDED.source_thread_id,
                                    agentflow_memories.source_thread_id
                                ),
                                updated_at = %s
                            RETURNING *
                            """,
                            (
                                item_id,
                                uid,
                                cat,
                                clean_key,
                                clean_content,
                                conf,
                                candidate.source_thread_id,
                                initial_created,
                                initial_updated,
                                now,
                            ),
                        )
                        row = await cur.fetchone()
                        assert row is not None
                        persisted.append(self._row_to_item(row))
            else:
                async with self._write_lock:
                    assert self._sqlite_conn is not None
                    try:
                        for (
                            candidate,
                            item_id,
                            uid,
                            cat,
                            clean_key,
                            clean_content,
                            conf,
                        ) in prepared:
                            now = _utc_now_iso()
                            initial_created = candidate.created_at or now
                            initial_updated = candidate.updated_at or now
                            async with self._sqlite_conn.execute(
                                """
                                INSERT INTO agentflow_memories (
                                    id, user_id, category, key, content,
                                    confidence, source_thread_id, created_at, updated_at
                                )
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                ON CONFLICT (user_id, category, key) DO UPDATE SET
                                    content = excluded.content,
                                    confidence = excluded.confidence,
                                    source_thread_id = COALESCE(
                                        excluded.source_thread_id,
                                        agentflow_memories.source_thread_id
                                    ),
                                    updated_at = ?
                                """,
                                (
                                    item_id,
                                    uid,
                                    cat,
                                    clean_key,
                                    clean_content,
                                    conf,
                                    candidate.source_thread_id,
                                    initial_created,
                                    initial_updated,
                                    now,
                                ),
                            ):
                                pass
                            async with self._sqlite_conn.execute(
                                """
                                SELECT * FROM agentflow_memories
                                WHERE user_id = ? AND category = ? AND key = ?
                                """,
                                (uid, cat, clean_key),
                            ) as cursor:
                                row = await cursor.fetchone()
                                assert row is not None
                                persisted.append(self._row_to_item(row))
                        await self._sqlite_conn.commit()
                    except Exception:
                        await self._sqlite_conn.rollback()
                        raise
        finally:
            for uid in affected_users:
                await self._cache_invalidate(uid)

        return persisted

    async def get_memory(self, memory_id: str) -> MemoryItem | None:
        """Fetch a single memory item by its unique ID."""
        await self._ensure_initialized()
        if self._backend == "postgres":
            assert self._pg_pool is not None
            async with self._pg_pool.connection() as conn, conn.cursor() as cur:
                await cur.execute(
                    "SELECT * FROM agentflow_memories WHERE id = %s",
                    (memory_id,),
                )
                row = await cur.fetchone()
        else:
            assert self._sqlite_conn is not None
            async with self._sqlite_conn.execute(
                "SELECT * FROM agentflow_memories WHERE id = ?",
                (memory_id,),
            ) as cursor:
                row = await cursor.fetchone()
        return self._row_to_item(row) if row is not None else None

    async def list_memories(
        self,
        user_id: str,
        category: MemoryCategory | None = None,
        limit: int = 50,
    ) -> list[MemoryItem]:
        """List memories for a user, optionally filtered by category (newest first)."""
        await self._ensure_initialized()
        limit = max(1, int(limit))
        items = await self._load_user_memories(user_id)
        if category is not None:
            items = [item for item in items if item.category == category]
        return items[:limit]

    async def get_relevant_memories(
        self,
        user_id: str,
        query: str = "",
        limit: int = 12,
    ) -> list[MemoryItem]:
        """Retrieve relevant memories: `profile` & `preference` first, then scored `fact` items.

        When `fact` items exist and `limit >= 2`, reserves slots for the highest-scoring facts
        (and balances profiles vs preferences) so abundant profile items cannot starve relevant
        facts or preferences.
        """
        await self._ensure_initialized()
        limit = max(0, int(limit))
        if limit == 0:
            return []

        items = await self._load_user_memories(user_id)
        if not items:
            return []

        raw_query_lower = query.strip().lower()
        query_tokens = _tokenize_text(raw_query_lower)
        now_ts = datetime.now(UTC).timestamp()

        profiles = [item for item in items if item.category == "profile"]
        preferences = [item for item in items if item.category == "preference"]
        facts = [item for item in items if item.category == "fact"]

        def _core_sort_key(item: MemoryItem) -> tuple[float, str]:
            kw = _keyword_score(item, query_tokens, raw_query_lower)
            rec = _recency_score(item.updated_at, now_ts)
            score = kw * 0.40 + item.confidence * 0.35 + rec * 0.25
            return (score, item.updated_at)

        def _fact_sort_key(item: MemoryItem) -> tuple[float, str]:
            kw = _keyword_score(item, query_tokens, raw_query_lower)
            rec = _recency_score(item.updated_at, now_ts)
            score = kw * 0.55 + rec * 0.30 + item.confidence * 0.15
            return (score, item.updated_at)

        profiles.sort(key=_core_sort_key, reverse=True)
        preferences.sort(key=_core_sort_key, reverse=True)
        facts.sort(key=_fact_sort_key, reverse=True)

        if limit == 1 or not facts:
            if not facts and profiles and preferences and len(profiles) + len(preferences) > limit:
                pref_slots = min(len(preferences), max(1, limit // 2))
                prof_slots = min(len(profiles), limit - pref_slots)
                selected = profiles[:prof_slots] + preferences[:pref_slots]
                if len(selected) < limit:
                    leftovers = profiles[prof_slots:] + preferences[pref_slots:]
                    selected.extend(leftovers[: limit - len(selected)])
                return selected[:limit]
            return (profiles + preferences + facts)[:limit]

        # Reserve slots for facts so excessive profile/preference items cannot starve facts
        reserved_fact_slots = min(len(facts), max(1, limit // 3))
        core_budget = limit - reserved_fact_slots

        if len(profiles) + len(preferences) <= core_budget:
            selected_profiles = profiles
            selected_preferences = preferences
        else:
            pref_slots = min(len(preferences), max(1, core_budget // 2)) if preferences else 0
            prof_slots = min(len(profiles), core_budget - pref_slots)
            remaining_core = core_budget - (prof_slots + pref_slots)
            if remaining_core > 0 and len(preferences) > pref_slots:
                extra_pref = min(remaining_core, len(preferences) - pref_slots)
                pref_slots += extra_pref
                remaining_core -= extra_pref
            if remaining_core > 0 and len(profiles) > prof_slots:
                extra_prof = min(remaining_core, len(profiles) - prof_slots)
                prof_slots += extra_prof
            selected_profiles = profiles[:prof_slots]
            selected_preferences = preferences[:pref_slots]

        selected_core = selected_profiles + selected_preferences
        fact_slots = limit - len(selected_core)
        return selected_core + facts[:fact_slots]

    async def delete_memory(self, memory_id: str) -> bool:
        """Delete a memory by ID and invalidate the owning user's cache."""
        await self._ensure_initialized()
        owner_user_id: str | None = None

        try:
            if self._backend == "postgres":
                assert self._pg_pool is not None
                async with self._pg_pool.connection() as conn, conn.cursor() as cur:
                    await cur.execute(
                        "DELETE FROM agentflow_memories WHERE id = %s RETURNING user_id",
                        (memory_id,),
                    )
                    row = await cur.fetchone()
                    if row is None:
                        return False
                    owner_user_id = row["user_id"]
            else:
                async with self._write_lock:
                    assert self._sqlite_conn is not None
                    async with self._sqlite_conn.execute(
                        "SELECT user_id FROM agentflow_memories WHERE id = ?",
                        (memory_id,),
                    ) as cursor:
                        row = await cursor.fetchone()
                    if row is None:
                        return False
                    owner_user_id = row["user_id"]
                    try:
                        async with self._sqlite_conn.execute(
                            "DELETE FROM agentflow_memories WHERE id = ?",
                            (memory_id,),
                        ):
                            pass
                        await self._sqlite_conn.commit()
                    except Exception:
                        await self._sqlite_conn.rollback()
                        raise
            return True
        finally:
            if owner_user_id is not None:
                await self._cache_invalidate(owner_user_id)

    async def close(self) -> None:
        """Close underlying database and Redis cache connections cleanly."""
        async with self._init_lock, self._write_lock:
            self._initialized = False
            if self._redis_client is not None:
                try:
                    await self._redis_client.aclose()
                except Exception as exc:  # noqa: BLE001 - best-effort Redis close on shutdown
                    logger.debug("Ignoring Redis close error on MemoryStore.close(): %s", exc)
                finally:
                    self._redis_client = None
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
