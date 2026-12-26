import io
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agentflow.config.settings import AgentFlowSettings
from agentflow.gateway.routers.knowledge import router
from agentflow.rag import build_search_tool
from agentflow.rag.loaders import MAX_BYTES, chunks, parse
from agentflow.rag.store import IndexStore


@pytest.fixture
def settings(tmp_path):
    cfg = AgentFlowSettings()
    cfg.persistence.sqlite_path = str(tmp_path / "project.db")
    return cfg


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("../a.txt", b"bad"),
        ("x.docx", b"bad"),
        ("x.pdf", b"bad"),
        ("x.exe", b"text"),
        ("binary.md", b"\x00"),
        ("x.json", b"{"),
        ("empty.csv", b""),
        ("big.txt", b"x" * (MAX_BYTES + 1)),
    ],
)
def test_bad_files(name, data):
    with pytest.raises(ValueError):
        parse(name, data)


def test_document_chunks():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml",
            '<w:document xmlns:w="urn:w"><w:p><w:r><w:t>Sample</w:t></w:r></w:p></w:document>',
        )
    assert parse("text.docx", buf.getvalue()) == ["Sample"]
    assert parse("data.csv", b"a,b\n1,2") == ["a,b\n1,2"]
    assert parse("data.json", b"{}") == ["{}"]
    assert chunks("test.pdf", ["intro", "next"])[1]["page"] == 2
    assert chunks("test.ts", ["export function start() {}"])[0]["symbol"] == "start"
    assert chunks("test.md", ["# Storage\nSample"])[0]["symbol"] == "Storage"
    assert max(len(c["text"]) for c in chunks("test.txt", ["x" * 8000])) <= 1400


def test_pdf_text():
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(300, 300)
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {
                    NameObject("/F1"): DictionaryObject(
                        {
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject("/Helvetica"),
                        }
                    )
                }
            )
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (Evidence) Tj ET")
    page[NameObject("/Contents")] = stream
    data = io.BytesIO()
    writer.write(data)
    assert "Evidence" in parse("intro.pdf", data.getvalue())[0]


def test_persistence_and_scope(settings):
    store = IndexStore(settings, "alice")
    base = store.create("design")
    store.upload(base, "overview.txt", b"old")
    store.upload(base, "overview.txt", b"new")
    assert not store.search(base, "old")["hits"]
    assert IndexStore(settings, "alice").source(base, "overview.txt") == "new"
    with pytest.raises(KeyError):
        IndexStore(settings, "bob").delete(base)
    assert not IndexStore(settings, "bob").list()
    assert "using BM25" in store.search(base, "new")["warning"]
    store.delete(base)
    with pytest.raises(KeyError):
        store.search(base, "new")


def test_hybrid_search(settings):
    store = IndexStore(settings, "alice")
    base = store.create("design")
    for i, text in enumerate(
        [
            "保存历史记录",
            "保存历史记录",
            "Parallel task scheduling",
            "EventStream reconnect",
            "Query customer database",
        ]
    ):
        store.upload(base, f"{i}.txt", text.encode())
    store.upload(base, "api.py", b"class Server:\n    def restart(self):\n        return True")
    assert len(store.search(base, "历史记录", mode="bm25")["hits"]) == 1
    assert "LSA" in store.search(base, "parallel", mode="dense")["method"]
    assert "coverage" in store.search(base, "parallel", rerank=True)["method"]
    assert "RRF" in store.search(base, "parallel", rerank=False)["method"]
    hits = store.search(base, "restart", symbol="restart", name="api.py")["hits"]
    assert hits[0]["start"] == 2 and hits[0]["end"] == 3
    tool = build_search_tool(settings, "alice")
    assert "api.py" in tool.invoke({"base_id": base, "query": "restart"})
    assert "Insufficient" in tool.invoke({"base_id": base, "query": "asldkjzz"})


def test_api(settings):
    app = FastAPI()
    app.state.runtime = SimpleNamespace(settings=settings)
    app.include_router(router)
    root = "/api/knowledge"
    with TestClient(app) as client:
        base = client.post(root, json={"name": "notes"}).json()["base_id"]
        url = root + "/" + base
        assert (
            client.post(url + "/documents", files={"file": ("a.md", b"# Intro\nDemo")}).json()[
                "chunks"
            ]
            == 1
        )
        assert client.get(root).json()["bases"][0]["documents"][0]["name"] == "a.md"
        assert client.get(url + "/search?q=Demo").json()["hits"][0]["symbol"] == "Intro"
        assert client.get(url + "/source?name=a.md").text == "# Intro\nDemo"
        assert client.get(url + "/source?name=a.md&user_id=other").status_code == 404
        assert client.get(url + "/report").status_code == 404
        assert client.delete(url).status_code == 200
        assert client.get(url + "/search?q=demo").status_code == 404
