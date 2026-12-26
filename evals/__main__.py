"""Run from the repository root using the backend environment, e.g. python -m evals --smoke."""

import argparse
import asyncio
import hashlib
import json
import os
import platform
import tempfile
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from agentflow.config.settings import AgentFlowSettings

from .dataset import FIXTURES, VERSION, dataset
from .metrics import STRATEGIES
from .report import export, save
from .runtime import execute, runtime

BASE = Path(__file__).resolve().parent


def fingerprint(config, tasks):
    h = hashlib.sha256(
        json.dumps([config, [t.export() for t in tasks]], sort_keys=True).encode()
    )
    for folder, glob in [
        (BASE.parent / "backend" / "agentflow", "**/*.py"),
        (BASE.parent / "backend" / "skills", "**/*.md"),
        (BASE, "*.py"),
        (FIXTURES, "*"),
    ]:
        for path in sorted(folder.glob(glob)):
            if path.is_file() and not (
                path.parent == BASE
                and path.name
                not in {"__main__.py", "dataset.py", "runtime.py", "score.py"}
            ):
                h.update(path.relative_to(BASE.parent).as_posix().encode() + b"\0")
                h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


async def run(args):
    tasks = [
        t
        for t in dataset()
        if t.split == ("dev" if args.smoke else "test")
        and (not args.category or t.category == args.category)
        and (not args.task or t.task_id == args.task)
    ]
    if not tasks or args.repeat < 1:
        raise SystemExit("Empty task selection or invalid repeats")
    settings = AgentFlowSettings()
    profile = settings.models.profiles[args.profile]
    if profile.provider != "mock" and not (
        args.allow_real and profile.resolve_api_key()
    ):
        raise SystemExit(
            "Real profiles require credentials and explicit --allow-real (may incur costs)."
        )
    plans = args.strategy or list(STRATEGIES)
    if len(set(plans)) != len(plans):
        raise SystemExit("Duplicate strategies")
    config = {
        "dataset": VERSION,
        "split": tasks[0].split,
        "strategies": plans,
        "mode": "MOCK" if profile.provider == "mock" else "REAL_MODEL",
        "profile": args.profile,
        "model": profile.model,
        "temperature": profile.temperature,
        "max_tokens": profile.max_tokens,
        "execution": settings.execution.model_dump(exclude={"strategy"}),
        "python": platform.python_version(),
        "os": platform.system() + " " + platform.release(),
        "machine": platform.machine(),
        "logical_cpus": os.cpu_count(),
        "dependencies": {
            p: version(p)
            for p in [
                "langgraph",
                "langchain-core",
                "langchain-openai",
                "pydantic",
                "aiosqlite",
            ]
        },
    }
    key = fingerprint(config, tasks)
    dest = BASE / "runs" / key
    dest.mkdir(parents=True, exist_ok=True)
    manifest = dest / "manifest.json"
    if not manifest.exists():
        save(
            manifest,
            dict(config, fingerprint=key, started=datetime.now(UTC).isoformat()),
        )
        save(dest / "tasks.json", [t.export() for t in tasks])
    print(dest, flush=True)
    rows = []
    async with AsyncExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        engines = {}
        for repeat in range(1, args.repeat + 1):
            for i, task in enumerate(tasks):
                # Rotate order to distribute cache warm-up across strategies.
                shift = (i + repeat - 1) % len(plans)
                for plan in plans[shift:] + plans[:shift]:
                    path = dest / f"{task.task_id}-{plan}-{repeat}.json"
                    if path.exists():
                        row = json.loads(path.read_text(encoding="utf8"))
                    else:
                        if plan not in engines:
                            engines[plan] = await stack.enter_async_context(
                                runtime(root / plan, plan, args.profile)
                            )
                        row = await execute(engines[plan], task)
                        row.update(strategy=plan, repeat=repeat)
                        save(path, row)
                    rows.append(
                        {
                            k: v
                            for k, v in row.items()
                            if k not in ("answer", "artifact_text")
                        }
                    )
                if (i + 1) % 10 == 0:
                    print(f"saved {len(rows)} runs", flush=True)

    output = dest if not args.export else args.export
    output.mkdir(exist_ok=True, parents=True)
    export(output, json.loads(manifest.read_text(encoding="utf8")), rows)
    print(f"{sum(r['success'] for r in rows)}/{len(rows)} passed; results at {output}")
    if any(
        r["status"] in {"timeout", "error", "cancelled"} or not r["routes"]
        for r in rows
    ):
        raise SystemExit("Run errors or missing routes; inspect saved records.")
    if args.smoke:
        for r in rows:
            # Single-agent execution cannot satisfy a mandatory two-worker contract.
            if r["strategy"] == "single" and r["category"] == "collaboration":
                if r["workers"] or r["success"] or r["failure"] != "missing_tool":
                    raise SystemExit("Single-agent control violated")
            elif not r["success"] or r["status"] == "partial":
                raise SystemExit(f"Smoke regression: {r['strategy']} {r['task_id']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Use five development contracts and check expected behavior",
    )
    parser.add_argument("--task")
    parser.add_argument("--category")
    parser.add_argument("--strategy", choices=STRATEGIES, action="append")
    parser.add_argument(
        "--profile", default="mock", choices=AgentFlowSettings().models.profiles
    )
    parser.add_argument(
        "--allow-real",
        action="store_true",
        help="Allow external inference and potential charges",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument(
        "--export",
        type=Path,
        help="Write sanitized metrics and reports to this directory",
    )
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
