"""Build a file:// compatible exhibit from public snapshots and benchmark exports."""

import argparse
import json
import re
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/showcase"
EVAL = ROOT / "evals/reports/mock"
PUBLIC = "https://github.com/yemuxi/AgentFlow/blob/"


def load(path):
    return path.read_text(encoding="utf8")


def dump(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


def trace(path):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        runs = [
            json.loads(r[0])
            for r in db.execute("SELECT payload FROM agentflow_traces ORDER BY started")
        ]
    run = next(
        r for r in runs if r["task_type"] == "repository" and r["status"] == "completed"
    )
    record = {
        k: run[k]
        for k in (
            "model",
            "started_at",
            "latency_ms",
            "model_calls",
            "retry_count",
            "total_tokens",
            "cost_usd",
            "strategy",
        )
    }
    keys = (
        "kind",
        "start_ms",
        "end_ms",
        "tool",
        "profile",
        "passed",
        "route",
        "complexity",
    )
    record["spans"] = [
        {k: span[k] for k in keys if k in span}
        for span in run["spans"]
        if span["kind"]
        in {"route", "tool_start", "verification", "done", "run_started"}
        or (span["kind"] == "subagent_update" and span["end_ms"] > span["start_ms"])
    ]
    assert [s.get("profile") for s in record["spans"] if "profile" in s] in (
        ["structure", "evidence"],
        ["evidence", "structure"],
    )
    assert run["model"] == "agentflow-demo-v1"
    dump(OUT / "recording.json", record)


def source_data(sha, report):
    sections = {}
    for part in report.split("\n## ")[1:]:
        title, _, content = part.partition("\n")
        sections[title] = content.replace("~~~text", "").replace("~~~", "").strip()
    files = []
    for path, href in re.findall(r"\[([^]]+):1\]\(([^)]+)\)", sections["Sampled tree"]):
        path = path.replace(r"\_", "_")
        assert href == f"{PUBLIC}{sha}/{path}#L1-L1"
        files.append([path, href])
    snippet = "engine/graph.py"
    path = next(p for p, _ in files if p.endswith(snippet))
    text = subprocess.check_output(["git", "show", f"{sha}:{path}"], cwd=ROOT).decode()
    lines = text.splitlines()
    i = next(i for i, line in enumerate(lines) if "def _github_command(" in line)
    return {
        "files": files,
        "stack": sections["Stack"],
        "map": sections["Architecture"],
        "deps": sections["Dependencies"],
        "code": "\n".join(lines[i : i + 13]),
        "source": f"{PUBLIC}{sha}/{path}#L{i + 1}-L{i + 13}",
    }


def build(args):
    if args.trace:
        trace(args.trace)
    if args.report:
        report = re.sub(r"(?m)^Follow-up .*\n", "", load(args.report))
        assert not re.search(r"(?<!\w)[a-f0-9]{32}(?!\w)", report)
        (OUT / "report.md").write_text(report, encoding="utf8")
    rag = json.loads(load(ROOT / "evals/retrieval/results.json"))
    snap = OUT / "source.json"
    if args.report:
        dump(snap, source_data(rag["sha"], load(OUT / "report.md")))
    source = json.loads(load(snap))
    assert all(rag["sha"] in url for _, url in source["files"])
    data = {
        "trace": json.loads(load(OUT / "recording.json")),
        "source": source,
        "rag": rag,
    }
    if not args.preview:
        summary = json.loads(load(EVAL / "summary.json"))
        manifest = summary["manifest"]
        assert manifest["mode"] == "MOCK" and manifest["split"] == "test"
        rows = json.loads(load(EVAL / "results.json"))
        assert len(rows) == sum(p["n"] for p in summary["strategies"].values())
        for plan, metrics in summary["strategies"].items():
            group = [r for r in rows if r["strategy"] == plan]
            assert len(group) == metrics["n"]
            assert sum(r["success"] for r in group) == metrics["successes"]
        keys = [
            "strategy",
            "category",
            "difficulty",
            "success",
            "exact_tools",
            "latency_ms",
            "input_tokens",
            "output_tokens",
            "cost_usd",
            "failure",
            "retries",
            "agents",
            "task_id",
            "repeat",
            "correct",
        ]
        data["bench"] = {
            "config": manifest,
            "rows": [[r[k] for k in keys] for r in rows],
            "keys": keys,
        }
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    (OUT / "data.js").write_text("const exhibit=" + content + ";\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--trace", type=Path, help="Optional isolated offline /deep demo trace SQLite"
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Optional public AgentFlow analysis markdown; requires full git history",
    )
    parser.add_argument(
        "--preview", action="store_true", help="Development only, omit benchmark"
    )
    build(parser.parse_args())
