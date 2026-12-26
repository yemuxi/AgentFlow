"""Portable exports regenerated from the same rows used for scoring."""

import csv
import io
import json
from html import escape

from .metrics import summarize


def save(path, data):
    temp = path.with_suffix(".tmp")
    if not isinstance(data, str):
        data = json.dumps(
            data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
    temp.write_text(data + "\n", encoding="utf8", newline="\n")
    temp.replace(path)


def chart(title, plans):
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 320" role="img">',
        f"<title>{escape(title)}</title>",
        '<rect width="900" height="320" rx="16" fill="#101b33"/>',
        '<g font-family="system-ui, sans-serif" fill="#f1f5f9">',
        f'<text x="30" y="40" font-size="21">{escape(title)}</text>',
        '<text x="160" y="81">Task success</text><text x="535" y="81">Mean latency</text>',
    ]
    peak = max(max(p["latency_ms"] for p in plans.values()), 1)
    for i, (name, p) in enumerate(plans.items()):
        y = 124 + 44 * i
        svg.append(f'<text x="30" y="{y}">{name}</text>')
        for x, width, label, color in (
            (160, 230 * p["success_rate"], f"{p['success_rate']:.1%}", "#5eead4"),
            (535, 200 * p["latency_ms"] / peak, f"{p['latency_ms']:.1f} ms", "#93c5fd"),
        ):
            svg.append(
                f'<rect x="{x}" y="{y - 14}" width="{width:.1f}" height="16" rx="4" fill="{color}"/>'
            )
            svg.append(f'<text x="{x + width + 12:.1f}" y="{y}">{label}</text>')
    return "\n".join(svg + ["</g></svg>"])


def export(folder, manifest, rows):
    summary = summarize(rows)
    plans = summary["strategies"]
    save(folder / "summary.json", dict(manifest=manifest, **summary))
    save(folder / "results.json", rows)
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=sorted(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                k: json.dumps(v) if isinstance(v, (dict, list)) else v
                for k, v in row.items()
            }
        )
    save(folder / "results.csv", stream.getvalue().rstrip())
    title = f"{manifest['mode']} · {manifest['model']} · {len(rows)} runs · {manifest['started'][:10]}"
    save(folder / "comparison.svg", chart(title, plans))
    text = [
        f"# {title}",
        "",
        f"Dataset {manifest['dataset']} · {manifest['split']} · fingerprint `{manifest['fingerprint']}`",
        "",
        "![Measured strategy comparison](comparison.svg)",
        "",
        (
            "Mock results measure workflow contracts only. Timings are machine specific. "
            "No cost or usage inferred from missing provider records. See [protocol](../../README.md)."
        ),
        "",
        "| Strategy | Difficulty | Passed | Answer only | Exact tools | Required tools | Mean ms | P95 ms | Mean tools | Agents | Tokens | USD (estimated) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s, plan in plans.items():
        for level, m in {"all": plan, **summary["by_difficulty"][s]}.items():
            text.append(
                f"| {s} | {level} | {m['successes']}/{m['n']} | {m['answer_correctness']:.1%} | {m['tool_selection_accuracy']:.1%} "
                f"| {m['required_tool_coverage']:.1%} | {m['latency_ms']:.1f} | {m['p95_ms']:.1f} "
                f"| {m['tool_calls']:.2f} | {m['agents']:.2f} | "
                f"{m['total_tokens'] if m['total_tokens'] is not None else 'Unknown'} | "
                f"{m['cost_usd'] if m['cost_usd'] is not None else 'Unknown'} |"
            )
    text.extend(
        [
            "",
            (
                "The collaboration subset requires two completed workers. A single agent cannot meet this process requirement. "
                "Answer only removes the worker-count and required-tool gates. A correct rejection can have a partial runtime status."
            ),
            "",
        ]
    )
    for s, plan in plans.items():
        collab = summary["by_category"][s].get("collaboration")
        if collab:
            text.append(
                f"- {s} · collaboration answer only {collab['answer_correctness']:.1%} vs full contract {collab['success_rate']:.1%}."
            )
    c = summary["correction"]
    if c:
        text.extend(
            [
                "",
                "## Paired correction ablation",
                "",
                (
                    f"Among {c['n']} paired runs, adaptive had {c['failures_before']} failed contracts. "
                    f"Verified attempted a correction in {c['attempts']} runs. "
                    f"{c['fixed']} failures became successes and {c['regressed']} successes became failures. "
                    f"Mean paired latency change {c['delta_latency_ms']:+.3f} ms."
                ),
            ]
        )
    text.extend(["", "## Failure counts", ""])
    for s, p in plans.items():
        text.append(f"- {s} · {p['failures']}")
    text.extend(
        [
            "",
            "[Task records](results.json) · [CSV](results.csv) · [All metrics](summary.json)",
        ]
    )
    save(folder / "report.md", "\n".join(text))
