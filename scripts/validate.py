"""Validate public reproducibility artifacts without regenerating timings."""

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evals.metrics import summarize
from evals.report import chart
from evals.retrieval.benchmark import summarize as retrieval_summary

report = ROOT / "evals/reports/mock"
rows = json.loads((report / "results.json").read_text(encoding="utf8"))
summary = json.loads((report / "summary.json").read_text(encoding="utf8"))
meta = summary.pop("manifest")
assert meta["mode"] == "MOCK" and meta["split"] == "test"
assert len({(r["task_id"], r["strategy"]) for r in rows}) == len(rows) == 600
assert json.loads(json.dumps(summarize(rows))) == summary
title = f"MOCK · {meta['model']} · {len(rows)} runs · {meta['started'][:10]}"
assert (
    chart(title, summarize(rows)["strategies"])
    == (report / "comparison.svg").read_text(encoding="utf8").strip()
)
with (report / "results.csv").open(encoding="utf8", newline="") as f:
    records = list(csv.DictReader(f))
    for row, other in zip(rows, records, strict=True):
        for key, value in row.items():
            if isinstance(value, (dict, list)):
                assert json.loads(other[key]) == value
            else:
                assert other[key] == (str(value) if value is not None else "")

rag = json.loads((ROOT / "evals/retrieval/results.json").read_text(encoding="utf8"))
assert len(rag["rows"]) == 80
for i, item in enumerate(rag["summary"]):
    assert retrieval_summary(rag["rows"][20 * i : 20 * i + 20]) == item

for name in [
    "README.md",
    "README_zh.md",
    "evals/README.md",
    "docs/architecture.md",
    "docs/distributed.md",
]:
    file = ROOT / name
    body = file.read_text(encoding="utf8")
    for link in re.findall(r"\]\(([^)\s]+)\)", body):
        if not link.startswith(("https://", "http://", "#")):
            assert (file.parent / link.split("#")[0]).exists(), (name, link)
    if name.startswith("README"):
        for key, item in summary["strategies"].items():
            line = next(
                line for line in body.splitlines() if line.startswith("| " + key + " |")
            )
            assert f"{item['successes']}/150" in line
            assert f"{item['latency_ms']:.1f}" in line
            assert f"{item['tool_selection_accuracy']:.1%}" in line
print(
    "600 run records, CSV, aggregate metrics, chart, 80 retrieval rows and local links verified."
)
