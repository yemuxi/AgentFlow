"""Short transactions on a separate SQLite file or the configured Postgres database."""

import asyncio
import json
import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

from agentflow.config.settings import PersistenceConfig

logger = logging.getLogger(__name__)


class TraceStore:
    def __init__(self, config: PersistenceConfig):
        self.config = config
        self.pg = config.checkpointer_backend == "postgres"

    def _connect(self):
        if self.pg:
            import psycopg

            return psycopg.connect(self.config.postgres_dsn, connect_timeout=3)
        path = self.config.resolved_sqlite_path().with_suffix(".traces.sqlite3")
        path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(path, timeout=1)

    def _query(self, owner, limit, row=None):
        with closing(self._connect()) as conn, conn:

            def execute(sql, *args):
                return conn.execute(sql.replace("?", "%s") if self.pg else sql, args)

            execute("""CREATE TABLE IF NOT EXISTS agentflow_traces (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, started TEXT NOT NULL, payload TEXT NOT NULL)""")
            execute("CREATE INDEX IF NOT EXISTS trace_time ON agentflow_traces(owner,started DESC)")
            cutoff = (datetime.now(UTC) - timedelta(days=30)).isoformat()
            if row is not None:
                execute("DELETE FROM agentflow_traces WHERE started < ?", cutoff)
                execute(
                    "INSERT INTO agentflow_traces VALUES (?,?,?,?) ON CONFLICT(id) DO NOTHING",
                    row["trace_id"],
                    owner,
                    row["started_at"],
                    json.dumps(row, allow_nan=False),
                )
                return
            records = execute(
                """SELECT payload FROM agentflow_traces
                WHERE owner=? AND started>=? ORDER BY started DESC LIMIT ?""",
                owner,
                cutoff,
                limit,
            )
            return [json.loads(record[0]) for record in records]

    async def save(self, trace):
        try:
            await asyncio.wait_for(asyncio.to_thread(self._query, trace.owner, 0, trace.data), 2)
        except Exception:  # noqa: BLE001 - monitoring must not interrupt execution
            logger.warning("Trace unavailable; run result unaffected")

    async def recent(self, owner, limit):
        return await asyncio.to_thread(self._query, owner, limit)
