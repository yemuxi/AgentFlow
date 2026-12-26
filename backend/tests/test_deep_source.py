"""Exercise static analysis and the HTTP boundary without fetching user repositories."""

import re

import httpx
import pytest

from agentflow.config.settings import AgentFlowSettings
from agentflow.github.parser import inspect, inventory
from agentflow.github.report import as_html
from agentflow.github.service import collect
from agentflow.rag.store import IndexStore
from agentflow.tools.github import Unavailable

SHA = "1" * 40
BLOB = "a" * 40
PATH = "src/main.py"
SOURCE = (
    "import pathlib\nclass Service:\n    def read(self):\n        return pathlib.Path('test')\n"
)


def row(path=PATH):
    return {"type": "blob", "mode": "100644", "size": len(SOURCE), "path": path, "sha": BLOB}


def test_inventory_constraints():
    rows = [
        row(p)
        for p in (
            "node_modules/app.js",
            "build/app.ts",
            "../app.py",
            "x.min.js",
            "x.d.ts",
            ".env",
            "a/test/foo.py",
            "x.png",
            "t/" * 9 + "app.ts",
        )
    ]
    rows.extend([{**row(), "size": 96001}, {**row(), "mode": "120000"}, {**row(), "sha": "../"}])
    assert inventory(rows) == []
    assert len(inventory([row(f"src/{i}.py") for i in range(300)])) == 10


def test_parser_locations():
    py = inspect(PATH, SOURCE)
    assert py.imports == ["pathlib"]
    assert py.symbols == [(2, "Service", ""), (3, "read", "")]
    assert (4, "read", "Path") in py.calls
    assert "unavailable" in inspect(PATH, "def !!!").note
    for ext in ["ts", "js", "tsx"]:
        m = inspect(
            "app." + ext, "import { read } from './io'\nexport function render() { read() }"
        )
        assert m.imports == ["./io"] and m.calls == [(2, "render", "read")]
        assert "lexical" in m.note


@pytest.fixture
def store(tmp_path):
    settings = AgentFlowSettings()
    settings.persistence.sqlite_path = str(tmp_path / "project.db")
    return IndexStore(settings, "alice")


async def test_report_cache_retrieval_and_partial_http(store):
    requests = []
    latest = SHA

    def respond(request):
        assert request.url.host == "api.github.com" and "authorization" not in request.headers
        p = request.url.path.removeprefix("/repos/org/repo")
        requests.append(p)
        if p == "":
            return httpx.Response(
                200, json={"private": False, "description": "<script>bad()</script>"}
            )
        if p == "/commits":
            return httpx.Response(200, json=[{"sha": latest, "commit": {"message": "docs"}}])
        if p == "/git/trees/" + latest:
            return httpx.Response(200, json={"tree": [row()], "truncated": True})
        if p == "/git/blobs/" + BLOB:
            return httpx.Response(200, text=SOURCE)
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        text = await collect(client, "org/repo", store)
        assert "Tree truncated" in text and "languages unavailable" in text
        assert "Cached commit" in await collect(client, "org/repo", store)
        assert requests.count("/git/trees/" + SHA) == 1
        latest = "2" * 40
        assert latest in await collect(client, "org/repo", store)
        assert requests.count("/git/blobs/" + BLOB) == 1
    assert len(store.list()) == 2
    base = store.list()[-1]["base_id"]
    assert store.report(base) == text
    with pytest.raises(ValueError):
        store.upload(base, "a.txt", b"override")
    assert "<script>" not in as_html(text)
    assert "<details>" in as_html(text) and '<a href="https://github.com/' in as_html(text)
    refs = re.findall(r"/blob/([a-f0-9]+)/(.+?)#L(\d+)-L(\d+)", text)
    assert refs and all(
        sha == SHA and path == PATH and 1 <= int(a) <= int(b) <= 4 for sha, path, a, b in refs
    )
    hit = store.search(base, "read")["hits"][0]
    assert hit["url"] == f"https://github.com/org/repo/blob/{SHA}/{PATH}#L3-L4"


@pytest.mark.parametrize("status", [200, 302, 403, 429])
async def test_private_redirect_rate_limit(store, status):
    def respond(req):
        assert req.url.path == "/repos/org/repo"
        return httpx.Response(
            status, json={"private": True}, headers={"Location": "https://example.org"}
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), follow_redirects=True
    ) as client:
        with pytest.raises(Unavailable):
            await collect(client, "org/repo", store)
    assert not store.list()
