"""Replay the actual public AgentFlow commit via local git objects; no HTTP or model calls."""

import asyncio
import subprocess
from collections import Counter
from pathlib import Path

import httpx
from agentflow.github import service
from agentflow.rag.store import IndexStore
from agentflow.tools.github import repository_name

SHA = "3bb413eca7acf971216fdf82bea9044321f0f9fd"
REPO = "yemuxi/AgentFlow"
ROOT = Path(__file__).resolve().parents[2]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=15)


def snapshot():
    tree = []
    sizes = Counter()
    for line in git("ls-tree", "-lr", SHA).decode().splitlines():
        meta, path = line.split("\t", 1)
        mode, kind, oid, size = meta.split()
        if kind != "blob":
            continue
        tree.append(
            {"mode": mode, "type": kind, "sha": oid, "path": path, "size": int(size)}
        )
        ext = Path(path).suffix
        if ext in {".py", ".ts", ".tsx", ".js", ".css"}:
            sizes[ext] += int(size)
    blobs = {r["sha"] for r in tree}
    commit = git("show", "-s", "--format=%s", SHA).decode().strip()

    def reply(request):
        path = request.url.path.removeprefix("/repos/" + REPO)
        if path == "":
            return httpx.Response(
                200,
                json={
                    "private": False,
                    "description": "Offline git replay · local file extension bytes only · no live activity",
                    "default_branch": "main",
                    "license": {"spdx_id": "MIT"},
                },
            )
        if path == "/commits":
            return httpx.Response(
                200, json=[{"sha": SHA, "commit": {"message": commit}}]
            )
        if path == f"/git/trees/{SHA}":
            return httpx.Response(200, json={"tree": tree})
        if path.startswith("/git/blobs/"):
            blob = path.split("/")[-1]
            if blob in blobs:
                return httpx.Response(200, content=git("cat-file", "blob", blob))
        if path == "/languages":
            return httpx.Response(200, json=sizes)
        return httpx.Response(404)

    return reply


async def replay(repository, settings, user_id):
    if repository_name(repository) != REPO:
        return "Error: Only AgentFlow is available in the offline fixture."
    reply = await asyncio.to_thread(snapshot)
    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        return await service.collect(client, REPO, IndexStore(settings, user_id))


def install_replay():
    """Only call inside an isolated replay process."""
    service.analyze = replay
