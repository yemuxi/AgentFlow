"""Isolated benchmark adapter. All commands still go through EngineRuntime and LangGraph."""

import asyncio
import shutil
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from agentflow.config.settings import AgentFlowSettings
from agentflow.engine import runner
from agentflow.events import EventType
from agentflow.sandbox.tools import build_sandbox_tools

from .dataset import FIXTURES, Task
from .score import score

ALLOWED = {
    "read_file",
    "write_file",
    "list_dir",
    "load_skill",
    "ask_clarification",
    "dispatch_subagents",
    "update_plan",
    "calculate",
}


def local_files(*args, **kwargs):
    return [
        tool for tool in build_sandbox_tools(*args, **kwargs) if tool.name in ALLOWED
    ]


class LocalRuntime(runner.EngineRuntime):
    def _build_tools_for_run(self, **kwargs):
        return [t for t in super()._build_tools_for_run(**kwargs) if t.name in ALLOWED]


@asynccontextmanager
async def runtime(root: Path, strategy: str, profile: str):
    settings = AgentFlowSettings()
    settings.execution.strategy = strategy
    settings.models.default_profile = profile
    settings.sandbox.workspace_root = str(root / "work")
    settings.persistence.sqlite_path = str(root / "state.db")
    settings.mcp.config_path = str(root / "no-mcp.json")
    settings.middleware.memory_injection.enabled = False
    settings.middleware.compression.enabled = False
    engine = LocalRuntime(settings)
    # Restrict worker candidates too, before the registry builds profile-specific tools.
    with (
        patch.object(runner, "build_sandbox_tools", local_files),
        patch.object(runner, "build_search_tools", return_value=[]),
    ):
        await engine.start()
        try:
            yield engine
        finally:
            await engine.stop()


async def execute(engine, task: Task):
    thread = uuid4().hex
    roots = engine.sandbox.mapper.ensure_thread_dirs(thread)
    shutil.copytree(FIXTURES, roots["/mnt/uploads"], dirs_exist_ok=True)
    (roots["/mnt/workspace"] / "empty").mkdir()
    archive = roots["/mnt/workspace"] / "archive"
    archive.mkdir()
    (archive / "last.txt").write_text("archive", encoding="utf8")
    events = []

    async def turn(method, message):
        rid = await method(thread, message, user_id=thread)
        async with aclosing(
            engine.bus.subscribe_events(thread, replay_history=True)
        ) as stream:
            async for event in stream:
                if event.run_id != rid:
                    continue
                events.append(event)
                if event.type == EventType.DONE:
                    return event.data["status"]
        raise RuntimeError("Event stream closed without a terminal event")

    state = {}
    start = perf_counter()
    try:
        async with asyncio.timeout(task.timeout):
            status = await turn(engine.submit_run, task.user_query)
            if (
                status == "interrupted"
                and task.category == "exceptions"
                and task.reference_data
            ):
                status = await turn(engine.submit_resume, task.reference_data)
        elapsed = perf_counter() - start
        state = await engine.get_thread_snapshot(thread)
    except TimeoutError:
        elapsed = perf_counter() - start
        await engine.cancel_run(thread)
        status = "timeout"

    def payloads(kind, action=None):
        return [
            e.data
            for e in events
            if e.type == kind and (not action or e.data.get("action") == action)
        ]

    def middleware(action):
        return payloads(EventType.MIDDLEWARE_EVENT, action)

    def usage(field):
        values = [e.get(field) for e in middleware("usage")]
        if values and None not in values:
            return sum(values)
        return None

    tools = [e["tool_name"] for e in payloads(EventType.TOOL_START)]
    ends = payloads(EventType.TOOL_END)
    routes = [e["route_type"] for e in middleware("route")]
    verifier = (middleware("verification") or [{}])[-1]
    messages = state.get("messages", [])
    answer = (
        messages[-1]["content"]
        if messages and messages[-1]["role"] == "assistant"
        else ""
    )
    workers = [
        {"profile": w.profile, "status": w.status.value, "duration_ms": w.duration_ms}
        for w in engine.subagent_manager.get_records(thread)
    ]
    artifact = None
    if task.scoring_method in {"artifact", "workflow"}:
        filename = (
            task.expected_output
            if task.scoring_method == "workflow"
            else task.reference_data
        )
        path = roots["/mnt/outputs"] / filename
        if path.is_file():
            artifact = path.read_text(encoding="utf8").strip()
    plan = state.get("plan")
    outcome = {
        "task_id": task.task_id,
        "category": task.category,
        "difficulty": task.difficulty,
        "status": status,
        "latency_ms": round(elapsed * 1000, 3),
        "answer": answer,
        "artifact_text": artifact,
        "tools": tools,
        "tool_calls": len(tools),
        "tool_finished": len(ends),
        "tool_errors": sum(bool(e.get("error")) for e in ends),
        "routes": routes,
        "workers": workers,
        "agents": len(workers) + 1,
        "model_calls": len(middleware("usage")),
        "input_tokens": usage("input_tokens"),
        "output_tokens": usage("output_tokens"),
        "cost_usd": usage("cost_usd"),
        "asked": any(
            e.get("question") for e in payloads(EventType.CLARIFICATION_REQUIRED)
        ),
        "breaker": bool(middleware("circuit_breaker_triggered")),
        "plan_complete": bool(plan) and all(s["status"] == "completed" for s in plan),
        "skill_loaded": bool(middleware("skill_loaded")),
        "retries": verifier.get("retry_count", 0),
        "issues": verifier.get("issues", []),
        "initial_verified": verifier.get("initial_passed"),
        "verified": verifier.get("passed"),
    }
    outcome.update(score(task, outcome))
    return outcome
