import asyncio
from collections import Counter

from .__main__ import fingerprint
from .dataset import FIXTURES, dataset
from .metrics import correction
from .report import save
from .runtime import execute, runtime
from .score import check_answer, score


def test_contracts_and_ground_truth():
    tasks = dataset()
    assert len({t.task_id for t in tasks}) == len(tasks)
    assert len({(t.user_query, t.reference_data) for t in tasks}) == len(tasks)
    assert Counter(t.category for t in tasks if t.split == "test") == {
        "retrieval": 30,
        "data": 30,
        "tools": 30,
        "collaboration": 30,
        "exceptions": 30,
    }
    sources = (FIXTURES / "source.txt").read_text(encoding="utf8")
    for t in tasks:
        if t.citation:
            url, line = t.citation.split("#")
            snippet = sources.split(url + "\n")[1].split("https://")[0]
            actual = next(s for s in snippet.splitlines() if s.startswith(line + " "))
            assert all(k in actual for k in t.expected_output)


def test_anchored_answer_and_independent_tool_check():
    t = next(t for t in dataset() if t.citation)
    row = {
        "answer": t.expected_output[0] + " " + t.citation,
        "status": "completed",
        "tools": [],
    }
    assert score(t, row)["failure"] == "missing_tool"
    row["tools"] = ["read_file"]
    assert score(t, row)["success"]
    row["answer"] += "9"
    assert score(t, row)["failure"] == "citation"
    assert not check_answer(t, t.user_query, {})
    numeric = next(t for t in dataset() if t.scoring_method == "number")
    assert not check_answer(numeric, "111", {})
    assert check_answer(numeric, "11.0", {})


def test_checkpoints_and_fingerprints(tmp_path):
    p = tmp_path / "task.json"
    save(p, False)
    save(p, True)
    assert p.read_text().strip() == "true"
    assert not p.with_suffix(".tmp").exists()
    assert fingerprint({"model": "mock"}, []) != fingerprint({"model": "other"}, [])
    assert fingerprint({}, dataset()) != fingerprint({}, [])


def test_paired_metrics_do_not_impute_missing_usage():
    base = {
        "repeat": 1,
        "task_id": "A",
        "input_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
    }
    left = {
        **base,
        "strategy": "adaptive",
        "success": False,
        "latency_ms": 7,
        "retries": 0,
    }
    right = {
        **base,
        "strategy": "verified",
        "success": True,
        "latency_ms": 8,
        "retries": 1,
    }
    assert correction([left]) is None
    result = correction([right, left])
    assert result["fixed"] == 1 and result["delta_latency_ms"] == 1
    assert result["delta_cost_usd"] is None and result["introduced_error_rate"] is None


def test_local_engine_and_correction(tmp_path):
    async def test():
        task = next(t for t in dataset() if t.user_query == "/read uploads/notes.md")
        async with runtime(tmp_path, "verified", "mock") as engine:
            row = await execute(engine, task)
            assert row["success"] and row["retries"] == 1
            assert row["tools"] == ["read_file", "read_file"]
            assert row["cost_usd"] is None

    asyncio.run(test())
