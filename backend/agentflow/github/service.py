"""Read-only public GitHub API access. All source is fetched by immutable blob id."""

import asyncio
import json
import re
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import httpx

from agentflow.rag.store import IndexStore
from agentflow.tools.github import Unavailable, repository_name

from .parser import inventory
from .report import render


class Client:
    def __init__(self, client, repo):
        self.root = f"https://api.github.com/repos/{repo}"
        self.http = client
        self.requests = 0
        self.size = 0
        self.gate = asyncio.Semaphore(4)
        self.limited = False

    async def get(self, path, raw=False):
        async with self.gate:
            if self.limited or self.requests >= 22:
                raise Unavailable("Request limit reached")
            self.requests += 1
            headers = {
                "Accept": "application/vnd.github.raw+json"
                if raw
                else "application/vnd.github+json",
                "Accept-Encoding": "identity",
            }
            async with self.http.stream(
                "GET", self.root + path, headers=headers, follow_redirects=False
            ) as r:
                if r.status_code in (403, 429):
                    self.limited = True
                    raise Unavailable("Rate limit or access denied")
                if r.status_code != 200:
                    raise Unavailable(f"GitHub HTTP {r.status_code}")
                data = bytearray()
                async for b in r.aiter_bytes(8192):
                    self.size += len(b)
                    if self.size > 5_000_000 or len(data) + len(b) > (96000 if raw else 3_000_000):
                        raise Unavailable("Download limit reached")
                    data.extend(b)
                if raw:
                    text = data.decode("utf-8-sig")
                    if "\0" in text or not text.strip() or text.count("\n") > 3000:
                        raise Unavailable("Binary, empty or too many lines")
                    return text
                return json.loads(data)


async def collect(client: httpx.AsyncClient, repo: str, store: IndexStore) -> str:
    start = monotonic()
    repo = repository_name(repo)
    gh = Client(client, repo)
    meta = await gh.get("")
    if meta.get("private") is not False:
        raise Unavailable("Only public repositories are supported")
    commits = await gh.get("/commits?per_page=3")
    sha = commits[0]["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise Unavailable("Invalid commit id")
    cached = await asyncio.to_thread(store.cached, repo, sha)
    if cached:
        return cached + "\n\nCached commit snapshot · metadata as captured."
    tree = await gh.get(f"/git/trees/{sha}?recursive=1")
    notes = []
    if tree.get("truncated") or len(tree["tree"]) > 10000:
        notes.append("Tree truncated")
    candidates = inventory(tree["tree"])
    activity = {"commits": commits}

    async def read(row):
        path, blob = row["path"], row["sha"]
        try:
            text = await asyncio.to_thread(store.blob, repo, blob)
            if text is None:
                text = await gh.get(f"/git/blobs/{blob}", raw=True)
            return path, (blob, text)
        except (httpx.HTTPError, ValueError, Unavailable):
            notes.append("Source unavailable: " + path)

    async def info(kind, path):
        try:
            data = await gh.get(path)
            if kind == "issues" or kind == "good first issue":
                data = [r for r in data if "pull_request" not in r]
            activity[kind] = data
        except (httpx.HTTPError, ValueError, Unavailable):
            notes.append(f"{kind} unavailable")

    results = await asyncio.gather(
        *(read(row) for row in candidates),
        info("languages", "/languages"),
        info("pulls", "/pulls?state=open&per_page=3"),
        info("issues", "/issues?state=open&per_page=12"),
        info("good first issue", "/issues?state=open&labels=good%20first%20issue&per_page=5"),
    )
    files = dict(r for r in results if r)
    if not files:
        if gh.limited:
            raise Unavailable("GitHub rate limit or access denied. Retry later.")
        raise Unavailable(
            "No readable source within limits. Check permissions, GitHub rate and file sizes."
        )
    base_id = uuid4().hex
    stats = {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "requests": gh.requests,
        "bytes": gh.size,
        "elapsed": monotonic() - start,
    }
    report = await asyncio.to_thread(
        render, repo, sha, meta, activity, files, base_id, notes, stats
    )
    return await asyncio.to_thread(store.snapshot, base_id, repo, sha, report, files)


async def analyze(repository, settings, user_id):
    try:
        async with asyncio.timeout(40), httpx.AsyncClient(timeout=10) as client:
            return await collect(client, repository, IndexStore(settings, user_id))
    except Unavailable as exc:
        return f"Error: {exc}"
    except (httpx.HTTPError, TimeoutError):
        return "Error: GitHub connection failed or timed out"
    except (ValueError, TypeError, IndexError, KeyError, AttributeError):
        return "Error: Invalid repository, source or GitHub response"
