"""Run from repository root with python -m evals.retrieval.benchmark."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import platform
import statistics
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from agentflow.config.settings import AgentFlowSettings
from agentflow.github import parser, service
from agentflow.rag import loaders, retrieval, store
from agentflow.rag.store import IndexStore

from .offline import REPO, SHA, replay

HERE = Path(__file__).resolve().parent
ROOT = "backend/agentflow/"
GRAPH = ROOT + "engine/graph.py"
RUNNER = ROOT + "engine/runner.py"
AGENTS = ROOT + "engine/subagents/manager.py"
MCP = ROOT + "mcp/manager.py"
WEB = "frontend/src/App.tsx"
# Each target is the declaration line of the responsible function in SHA.
LABELS = [
    ("route explicit github repository command", GRAPH, 117),
    ("prepare middleware before agent node", GRAPH, 158),
    ("wrap individual tool execution errors", GRAPH, 278),
    ("condition for tool calls versus finalize node", GRAPH, 385),
    ("thread lock for serialized requests", RUNNER, 234),
    ("publish resume command with payload", RUNNER, 374),
    ("cancel local run", RUNNER, 401),
    ("inspect thread snapshot history", RUNNER, 431),
    ("build middleware chain order", RUNNER, 570),
    ("subagent task timeout specification", AGENTS, 83),
    ("permit release exactly once", AGENTS, 233),
    ("parallel dispatch batch", AGENTS, 509),
    ("stop executor and cancel pending workers", AGENTS, 683),
    ("convert json schema to python types", MCP, 97),
    ("stdio server environment variables", MCP, 267),
    ("reload MCP connections", MCP, 615),
    ("allowed CORS origins", ROOT + "gateway/app.py", 27),
    ("handle reconnect to event stream", WEB, 82),
    ("submit answer to pending clarification", WEB, 479),
    ("upload file handler", WEB, 515),
]
CONFIGS = [("bm25", False), ("dense", False), ("hybrid", False), ("hybrid", True)]
K = 5


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    tmp.replace(path)


def measure(index, base_id, query, target, line, mode, rerank):
    start = time.perf_counter()
    result = index.search(base_id, query, K, mode, rerank)
    elapsed = (time.perf_counter() - start) * 1000
    if mode != "bm25" and "LSA" not in result["method"]:
        raise RuntimeError(result["warning"])
    hits = result["hits"]
    rank = next(
        (
            i
            for i, h in enumerate(hits, 1)
            if h["name"] == target and h["start"] <= line <= h["end"]
        ),
        None,
    )
    valid = 0
    for h in hits:
        source = index.source(base_id, h["name"]).splitlines()
        actual = "\n".join(source[h["start"] - 1 : h["end"]])
        expected = f"https://github.com/{REPO}/blob/{SHA}/{h['name']}#L{h['start']}-L{h['end']}"
        valid += int(h["text"] in actual and actual and expected == h["url"])
    return {
        "method": result["method"],
        "query": query,
        "target": target,
        "line": line,
        "rank": rank,
        "latency_ms": round(elapsed, 4),
        "valid": valid,
        "urls": [h["url"] for h in hits],
    }


def summarize(rows):
    ranks = [row["rank"] for row in rows]
    recall = sum(r is not None for r in ranks) / len(rows)
    return {
        "method": rows[0]["method"],
        "queries": len(rows),
        "recall": recall,
        "precision": recall / K,
        "mrr": sum(1 / r for r in ranks if r) / len(rows),
        "ndcg": sum(1 / math.log2(r + 1) for r in ranks if r) / len(rows),
        "citation_accuracy": sum(row["valid"] for row in rows)
        / sum(len(row["urls"]) for row in rows),
        "latency_ms": statistics.mean(row["latency_ms"] for row in rows),
    }


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--output", type=Path, default=HERE / "results.json")
    cli.add_argument(
        "--fresh",
        action="store_true",
        help="Run all queries even when matching results exist.",
    )
    args = cli.parse_args()
    paths = [Path(m.__file__) for m in (retrieval, loaders, store, parser, service)] + [
        Path(__file__),
        HERE / "offline.py",
    ]
    fingerprint = hashlib.sha256(
        b"".join(p.read_bytes().replace(b"\r\n", b"\n") for p in paths)
        + str(
            (
                SHA,
                np.__version__,
                platform.python_version(),
                platform.system(),
                platform.machine(),
            )
        ).encode()
    ).hexdigest()
    path = args.output
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    if args.fresh or data.get("fingerprint") != fingerprint:
        data = {
            "fingerprint": fingerprint,
            "type": "OFFLINE",
            "sha": SHA,
            "date": datetime.now(UTC).isoformat(timespec="seconds"),
            "k": K,
            "numpy": np.__version__,
            "python": platform.python_version(),
            "os": platform.system(),
            "machine": platform.machine(),
            "rows": [],
        }
    with tempfile.TemporaryDirectory() as tmp:
        settings = AgentFlowSettings()
        settings.persistence.sqlite_path = str(Path(tmp) / "evaluation.db")
        asyncio.run(replay(REPO, settings, "eval"))
        index = IndexStore(settings, "eval")
        base = index.list()[0]
        data["chunks"] = sum(d["chunks"] for d in base["documents"])
        rows = data["rows"]
        for i, config in enumerate(CONFIGS):
            for j, label in enumerate(LABELS):
                if i * len(LABELS) + j >= len(rows):
                    rows.append(measure(index, base["base_id"], *label, *config))
                    write(path, data)
        data["summary"] = [
            summarize(rows[i : i + len(LABELS)])
            for i in range(0, len(rows), len(LABELS))
        ]
        write(path, data)
        print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()
