"""Workspace-local, owner-scoped index. Private uploads and public snapshots stay separate."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from urllib.parse import quote
from uuid import uuid4

from .loaders import chunks, parse
from .retrieval import retrieve


def citation(repository: str, sha: str, name: str, start: int, end: int) -> str:
    return f"https://github.com/{repository}/blob/{sha}/{quote(name)}#L{start}-L{end}"


class IndexStore:
    def __init__(self, settings, user_id: str):
        self.path = settings.persistence.resolved_sqlite_path().with_suffix(".knowledge.sqlite3")
        self.owner = user_id

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            db.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS bases (
                    base_id TEXT PRIMARY KEY,owner TEXT NOT NULL,name TEXT NOT NULL,
                    repository TEXT,sha TEXT,report TEXT,UNIQUE(owner,repository,sha)
                );
                CREATE TABLE IF NOT EXISTS documents (
                    base_id TEXT NOT NULL REFERENCES bases ON DELETE CASCADE,
                    name TEXT NOT NULL,digest TEXT NOT NULL,source TEXT NOT NULL,
                    fragments TEXT NOT NULL,chunks INTEGER NOT NULL,blob TEXT,
                    PRIMARY KEY(base_id,name)
                );
                CREATE INDEX IF NOT EXISTS by_blob ON documents(blob);
            """)
            with db:
                yield db
        finally:
            db.close()

    def _base(self, db, base_id):
        row = db.execute(
            "SELECT * FROM bases WHERE owner=? AND base_id=?", (self.owner, base_id)
        ).fetchone()
        if not row:
            raise KeyError("Unknown knowledge base")
        return row

    def create(self, name: str) -> str:
        if not 1 <= len(name.strip()) <= 100:
            raise ValueError("Invalid knowledge base name")
        base_id = uuid4().hex
        with self.connection() as db:
            db.execute(
                "INSERT INTO bases(base_id,owner,name) VALUES(?,?,?)",
                (base_id, self.owner, name.strip()),
            )
        return base_id

    def list(self):
        with self.connection() as db:
            bases = db.execute(
                "SELECT base_id,name,repository,sha FROM bases WHERE owner=? ORDER BY rowid DESC",
                (self.owner,),
            )
            return [
                dict(
                    row,
                    documents=[
                        dict(doc)
                        for doc in db.execute(
                            "SELECT name,chunks FROM documents WHERE base_id=? ORDER BY name",
                            (row["base_id"],),
                        )
                    ],
                )
                for row in bases
            ]

    def delete(self, base_id):
        with self.connection() as db:
            if (
                db.execute(
                    "DELETE FROM bases WHERE owner=? AND base_id=?", (self.owner, base_id)
                ).rowcount
                == 0
            ):
                raise KeyError

    def upload(self, base_id: str, name: str, data: bytes):
        digest = hashlib.sha256(data).hexdigest()
        with self.connection() as db:
            if self._base(db, base_id)["repository"]:
                raise ValueError("Repository snapshots are read only")
            old = db.execute(
                "SELECT chunks FROM documents WHERE base_id=? AND name=? AND digest=?",
                (base_id, name, digest),
            ).fetchone()
            if old:
                return {"name": name, "chunks": old["chunks"]}
        pages = parse(name, data)
        parts = chunks(name, pages)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._base(db, base_id)
            db.execute(
                "INSERT OR REPLACE INTO documents VALUES(?,?,?,?,?,?,NULL)",
                (
                    base_id,
                    name,
                    digest,
                    "\n\f\n".join(pages),
                    json.dumps(parts, ensure_ascii=False),
                    len(parts),
                ),
            )
            count, size, n = db.execute(
                "SELECT count(*),sum(length(source)),sum(chunks) FROM documents WHERE base_id=?",
                (base_id,),
            ).fetchone()
            if count > 100 or size > 4 * 1024 * 1024 or n > 4000:
                raise ValueError("Base limit is 100 files, 4M characters or 4000 chunks")
        return {"name": name, "chunks": len(parts)}

    def source(self, base_id, name):
        with self.connection() as db:
            self._base(db, base_id)
            row = db.execute(
                "SELECT source FROM documents WHERE base_id=? AND name=?", (base_id, name)
            ).fetchone()
            if not row:
                raise KeyError
            return row[0]

    def report(self, base_id):
        with self.connection() as db:
            report = self._base(db, base_id)["report"]
            if not report:
                raise KeyError
            return report

    def cached(self, repository, sha):
        with self.connection() as db:
            row = db.execute(
                "SELECT report FROM bases WHERE owner=? AND repository=? AND sha=?",
                (self.owner, repository, sha),
            ).fetchone()
            return row[0] if row else None

    def blob(self, repository, blob):
        with self.connection() as db:
            row = db.execute(
                """SELECT source FROM documents JOIN bases USING(base_id)
                           WHERE owner=? AND repository=? AND blob=? LIMIT 1""",
                (self.owner, repository, blob),
            ).fetchone()
            return row[0] if row else None

    def snapshot(self, base_id, repository, sha, report, files):
        with self.connection() as db:
            if not db.execute(
                "INSERT OR IGNORE INTO bases VALUES(?,?,?,?,?,?)",
                (base_id, self.owner, f"{repository} @ {sha[:8]}", repository, sha, report),
            ).rowcount:
                return db.execute(
                    "SELECT report FROM bases WHERE owner=? AND repository=? AND sha=?",
                    (self.owner, repository, sha),
                ).fetchone()[0]
            for path, (blob, source) in files.items():
                parts = chunks(path, [source])
                db.execute(
                    "INSERT INTO documents VALUES(?,?,?,?,?,?,?)",
                    (
                        base_id,
                        path,
                        hashlib.sha256(source.encode()).hexdigest(),
                        source,
                        json.dumps(parts, ensure_ascii=False),
                        len(parts),
                        blob,
                    ),
                )
            return report

    def search(self, base_id, q, k=5, mode="hybrid", rerank=False, name=None, symbol=None):
        rows = []
        with self.connection() as db:
            base = self._base(db, base_id)
            for doc in db.execute(
                "SELECT name,fragments FROM documents WHERE base_id=? ORDER BY name", (base_id,)
            ):
                if name and doc["name"] != name:
                    continue
                for part in json.loads(doc["fragments"]):
                    if symbol and part["symbol"] != symbol:
                        continue
                    url = (
                        citation(
                            base["repository"], base["sha"], doc["name"], part["start"], part["end"]
                        )
                        if base["repository"]
                        else None
                    )
                    rows.append(dict(part, name=doc["name"], url=url))
        return retrieve(rows, q, k, mode, rerank)
