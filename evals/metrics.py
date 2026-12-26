"""Task-weighted metrics except for pooled tool execution. Never impute missing usage."""

import math
from collections import Counter
from statistics import mean

STRATEGIES = ("single", "fixed", "adaptive", "verified")


def avg(values):
    return mean(values) if values and None not in values else None


def aggregate(rows):
    def values(key):
        return [r[key] for r in rows]

    n = len(rows)
    latencies = sorted(values("latency_ms"))
    eligible = [v for v in values("citation") if v is not None]
    ended = sum(values("tool_finished"))
    counts = Counter(v for v in values("failure") if v)
    inputs = avg(values("input_tokens"))
    outputs = avg(values("output_tokens"))
    successes = sum(values("success"))
    return dict(
        n=n,
        successes=successes,
        success_rate=successes / n,
        error_rate=(n - successes) / n,
        tool_selection_accuracy=avg(values("exact_tools")),
        required_tool_coverage=avg(values("tools_ok")),
        tool_execution_success_rate=1 - sum(values("tool_errors")) / ended
        if ended
        else None,
        tool_finished=ended,
        answer_correctness=avg(values("correct")),
        citation_accuracy=avg(eligible),
        citation_n=len(eligible),
        latency_ms=avg(latencies),
        **{f"p{k}_ms": latencies[math.ceil(k * n / 100) - 1] for k in (50, 95, 99)},
        input_tokens=inputs,
        output_tokens=outputs,
        total_tokens=inputs + outputs if None not in (inputs, outputs) else None,
        cost_usd=avg(values("cost_usd")),
        tool_calls=avg(values("tool_calls")),
        agents=avg(values("agents")),
        retries=avg(values("retries")),
        model_calls=avg(values("model_calls")),
        timeout_rate=counts["timeout"] / n,
        failures=dict(counts),
        routes=dict(Counter(r["routes"][-1] for r in rows if r["routes"])),
        run_status=dict(Counter(values("status"))),
    )


def correction(rows):
    lookup = {(r["strategy"], r["task_id"], r["repeat"]): r for r in rows}
    pairs = [
        (r, lookup["verified", t, i])
        for (s, t, i), r in lookup.items()
        if s == "adaptive" and ("verified", t, i) in lookup
    ]
    if not pairs:
        return None
    bad = sum(not a["success"] for a, b in pairs)
    good = len(pairs) - bad
    fixed = sum(not a["success"] and b["success"] for a, b in pairs)
    regressed = sum(a["success"] and not b["success"] for a, b in pairs)
    attempted = sum(b["retries"] > 0 for a, b in pairs)
    return dict(
        n=len(pairs),
        initial_error_rate=bad / len(pairs),
        failures_before=bad,
        attempts=attempted,
        fixed=fixed,
        regressed=regressed,
        recovery_rate=fixed / bad if bad else None,
        introduced_error_rate=regressed / good if good else None,
        **{
            f"delta_{k}": avg(
                [b[k] - a[k] if None not in (b[k], a[k]) else None for a, b in pairs]
            )
            for k in (
                "latency_ms",
                "input_tokens",
                "output_tokens",
                "cost_usd",
                "retries",
            )
        },
    )


def summarize(rows):
    def grouped(items, key):
        return {
            v: aggregate([r for r in items if r[key] == v])
            for v in sorted({r[key] for r in items})
        }

    plans = [s for s in STRATEGIES if any(r["strategy"] == s for r in rows)]
    variability = {}
    for s in plans:
        runs = list(grouped([r for r in rows if r["strategy"] == s], "repeat").values())
        if len(runs) > 1:
            variability[s] = {
                key: [min(r[key] for r in runs), max(r[key] for r in runs)]
                for key in ("success_rate", "latency_ms", "tool_selection_accuracy")
            }
    return {
        "repeat_ranges": variability,
        "strategies": {
            s: aggregate([r for r in rows if r["strategy"] == s]) for s in plans
        },
        "correction": correction(rows),
        **{
            f"by_{k}": {
                s: grouped([r for r in rows if r["strategy"] == s], k) for s in plans
            }
            for k in ("difficulty", "category", "repeat")
        },
    }
