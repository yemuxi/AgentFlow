"""Structural acceptance checks and bounded repairs. No hidden model calls or writes."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from urllib.parse import unquote

from langchain_core.messages import AIMessage, ToolMessage

from agentflow.engine.middleware.base import MiddlewareContext
from agentflow.engine.routing import calculate, call_tool, command, current_turn
from agentflow.engine.state import AgentState
from agentflow.events import EventType
from agentflow.sandbox.base import SandboxSecurityError, VirtualPathMapper

SOURCE = re.compile(
    r"https://github\.com/[\w.-]+/[\w.-]+/blob/[0-9a-f]{40}/[^\s)#]+#L([0-9]{1,9})(?:-L([0-9]{1,9}))?"
)


async def verified_sources(name: str, text: str, ctx: MiddlewareContext) -> dict:
    """Only owner-visible, SHA-pinned indexed lines can substantiate a citation."""
    if name not in {"github_deep", "knowledge_search"} or not SOURCE.search(text):
        return {}

    from agentflow.rag.store import IndexStore

    def validate():
        store = IndexStore(ctx.settings, ctx.user_id)
        urls = []
        lengths = {}
        with store.connection() as db:
            for match in SOURCE.finditer(text):
                url = match[0]
                repo, suffix = url.removeprefix("https://github.com/").split("/blob/", 1)
                sha, path = suffix.split("/", 1)
                key = (repo, sha, unquote(path.split("#")[0]))
                if key not in lengths:
                    if len(lengths) >= 128:
                        continue
                    row = db.execute(
                        """SELECT source FROM documents JOIN bases USING(base_id)
                           WHERE owner=? AND repository=? AND sha=? AND documents.name=?""",
                        (ctx.user_id, *key),
                    ).fetchone()
                    lengths[key] = len(row[0].splitlines()) if row else 0
                if 1 <= int(match[1]) <= int(match[2] or match[1]) <= lengths[key]:
                    urls.append(url)
        return {"verified_sources": urls}

    return await asyncio.to_thread(validate)


def failed(message: ToolMessage) -> bool:
    return bool(
        message.additional_kwargs.get("tool_error")
        or message.additional_kwargs.get("loop_circuit_broken")
        or str(message.content)
        .lstrip()
        .startswith(
            (
                "Error:",
                "Error executing tool",
                "MCP Tool Error",
                "Search error",
                "Fetch error",
                "Blocked by SSRF policy:",
            )
        )
    )


def checks(query: str, text: str, tools: list[ToolMessage], ctx: MiddlewareContext) -> list[str]:
    """Evaluate only facts we can check from this turn's evidence, never semantic correctness."""
    issues = []
    if text.startswith("Error: incomplete command"):
        issues.append("incomplete_arguments")
    if not text.strip():
        issues.append("empty_answer")
    parsed = command(query)
    if parsed:
        name, args = parsed
        matching = [m for m in tools if m.name == name]
        if not matching:
            issues.append("missing_tool")
        if name == "calculate" and calculate.invoke(args) != text.strip():
            issues.append("numeric_mismatch")
        if name == "github_deep" and not text.startswith("Error"):
            if any(
                section not in text
                for section in ("## Overview", "## Architecture", "## Source", "## Scope")
            ):
                issues.append("missing_sections")
            if not SOURCE.search(text):
                issues.append("insufficient_source_evidence")
        if name == "knowledge_search" and re.search(
            r"insufficient evidence|证据不足", text, re.IGNORECASE
        ):
            issues.append("insufficient_evidence")
    if query.lower().startswith("/read-json ") or (
        not parsed
        and re.search(
            r"return (?:only )?json|json only|输出\s*json|只返回\s*json", query, re.IGNORECASE
        )
    ):
        try:
            obj = json.loads(text)
            fields = re.search(
                r"(?:required fields|必填字段)\s*[:：]\s*([\w,， ]+)", query, re.IGNORECASE
            )
            if fields and (
                not isinstance(obj, dict)
                or any(key.strip() not in obj for key in re.split("[,，]", fields[1]))
            ):
                issues.append("missing_fields")
        except (ValueError, RecursionError):
            issues.append("invalid_json")
    for i, msg in enumerate(tools):
        if failed(msg):
            if not any(
                t.name == msg.name and t.tool_call_id.startswith("repair_") and not failed(t)
                for t in tools[i + 1 :]
            ):
                issues.append("tool_failure")
            continue
        if msg.name in ("dispatch_subagents", "execute_command"):
            try:
                obj = json.loads(str(msg.content).split("\n\n[LoopDetection Warning]")[0])
                if msg.name == "dispatch_subagents":
                    if not obj["subagents"] or any(
                        t["status"] != "completed" for t in obj["subagents"]
                    ):
                        issues.append("incomplete_subtasks")
                elif obj["exit_code"] != 0 or obj.get("timed_out"):
                    issues.append("command_failure")
            except (KeyError, TypeError, ValueError, RecursionError):
                issues.append("malformed_tool_result")
    # Match exact SHA, path and line range against the parser's observed evidence.
    sources = {
        url
        for t in tools
        if t.name in {"github_deep", "knowledge_search"} and not failed(t)
        for url in t.additional_kwargs.get("verified_sources", [])
    }
    if not parsed or parsed[0] in {"github_deep", "knowledge_search"}:
        for m in SOURCE.finditer(text):
            if m.group(0) not in sources or int(m[1]) < 1 or (m[2] and int(m[2]) < int(m[1])):
                issues.append("unsupported_citation")
        if re.search(r"https://github\.com/[^/\s]+/[^/\s]+/blob/", SOURCE.sub("", text)):
            issues.append("unpinned_citation")
    if not parsed:
        outputs = set(re.findall(r"/mnt/outputs/[\w./-]+", query + " " + text))
        mapper = VirtualPathMapper(ctx.settings.sandbox.resolved_workspace_root())
        for path in outputs:
            try:
                if not mapper.to_host_path(ctx.thread_id, path.rstrip(".")).is_file():
                    issues.append("missing_artifact")
            except (SandboxSecurityError, OSError, ValueError):
                issues.append("invalid_artifact")
        if "incomplete_subtasks" in issues and re.search(
            r"全部完成|all (?:steps|tasks) completed", text, re.IGNORECASE
        ):
            issues.append("contradictory_completion")
    return sorted(set(issues))


def retry_call(query: str, results: list[ToolMessage]) -> AIMessage | None:
    """Limit automatic retries to read-only commands and specific recoverable faults."""
    parsed = command(query)
    if not parsed or not results or not failed(results[-1]):
        return None
    name, args = parsed
    if name != results[-1].name or results[-1].additional_kwargs.get("loop_circuit_broken"):
        return None
    if (
        name in {"read_file", "list_dir"}
        and re.fullmatch(r"(?:uploads|outputs|workspace)/[^:]+", args["path"])
        and ".." not in args["path"].split("/")
    ):
        args["path"] = "/mnt/" + args["path"]
    elif name in {"knowledge_search", "github_repository"} and re.search(
        r"timeout|timed out|connection|temporarily unavailable",
        str(results[-1].content),
        re.IGNORECASE,
    ):
        pass
    else:
        return None
    reply = call_tool(name, args)
    reply.tool_calls[0]["id"] = "repair_" + reply.tool_calls[0]["id"]
    return reply


async def verify(state: AgentState, ctx: MiddlewareContext, *, can_retry: bool) -> dict[str, Any]:
    history = state["messages"]
    query, results = current_turn(history)
    reply = history[-1]
    text = str(reply.content)
    issues = checks(query, text, results, ctx)
    old = state.get("verification") or {}
    count = old.get("retry_count", 0)
    initial_passed = old.get("initial_passed", not issues)
    cfg = ctx.settings.execution
    parsed = command(query)
    retry = None
    if issues and cfg.strategy == "verified" and count < cfg.max_retries and can_retry:
        retry = retry_call(query, results)
        if retry:
            count += 1
        elif parsed and "invalid_json" in issues:
            fence = re.fullmatch(
                r"\s*\x60{3}(?:json)?\s*(.*?)\s*\x60{3}\s*", text, re.DOTALL | re.IGNORECASE
            )
            if fence:
                candidate = fence[1]
                remaining = checks(query, candidate, results, ctx)
                if "invalid_json" not in remaining:
                    count += 1
                    text, issues = candidate, remaining

    report = {
        "passed": not issues,
        "initial_passed": initial_passed,
        "retry_count": count,
        "issues": issues,
        "retry_pending": bool(retry),
    }
    await ctx.emit_event(
        EventType.MIDDLEWARE_EVENT,
        {
            "middleware": "verifier",
            "action": "verification",
            **report,
        },
    )
    if retry:
        return {"verification": report, "messages": [retry]}

    updates: dict[str, Any] = {"verification": report}
    note = ""
    if issues and cfg.strategy == "verified":
        note = "\n\n⚠ Partial result · 未通过核验：" + ", ".join(issues)
    if parsed or note:
        token = (text if parsed else "") + note
        if token:
            await ctx.emit_event(EventType.TOKEN, {"token": token, "content": token})
        updates["messages"] = [reply.model_copy(update={"content": text + note})]
    return updates
