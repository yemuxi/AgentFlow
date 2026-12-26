"""Deterministic routing and read-only command plans for the lead graph."""

from __future__ import annotations

import ast
import json
import operator
import re
from decimal import Decimal, DecimalException, localcontext
from typing import Any, Literal
from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from agentflow.config.settings import ExecutionConfig

COMMANDS = {
    "/github": ("github_repository", "repository"),
    "/deep": ("github_deep", "repository"),
    "/kb": ("knowledge_search", "base_id query"),
    "/read": ("read_file", "path"),
    "/read-json": ("read_file", "path"),
    "/ls": ("list_dir", "path"),
    "/calc": ("calculate", "expression"),
}


def arithmetic(expression: str) -> str:
    """Decimal arithmetic with a small grammar. Never compile or evaluate input as Python."""
    if not re.fullmatch(r"[0-9.+*/() \t-]{1,256}", expression):
        raise ValueError("Expected a decimal expression")
    operations = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
    }

    def visit(node: ast.AST) -> Decimal:
        if isinstance(node, ast.Constant) and isinstance(node.value, (float, int)):
            return Decimal(ast.get_source_segment(expression, node))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and type(node.op) in operations:
            return operations[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError("Unsupported operation")

    with localcontext() as ctx:
        ctx.prec = 28
        result = visit(ast.parse(expression, mode="eval").body)
        return format(result.normalize(), "f") if result else "0"


@tool
def calculate(expression: str) -> str:
    """Compute a decimal expression (+, -, *, /, parentheses) with 28 significant digits."""
    try:
        return arithmetic(expression.strip())
    except (ValueError, SyntaxError, DecimalException):
        return "Error: invalid arithmetic expression or division by zero."


class RouterDecision(BaseModel):
    route_type: Literal["DIRECT_TOOL", "SINGLE_AGENT", "MULTI_AGENT", "CLARIFICATION"]
    complexity_score: int
    complexity_level: Literal["simple", "medium", "complex"]
    confidence: float
    selected_tools: list[str]
    selected_agents: list[str]
    model_profile: str
    estimated_budget: dict[str, int]
    reason_summary: str
    strategy: str


def current_turn(messages: list[BaseMessage]) -> tuple[str, list[ToolMessage]]:
    start = next(
        (i for i in reversed(range(len(messages))) if isinstance(messages[i], HumanMessage)), -1
    )
    query = str(messages[start].content).strip() if start >= 0 else ""
    tools = [m for m in messages[start + 1 :] if isinstance(m, ToolMessage)]
    parsed = command(query)
    if parsed and parsed[0] == "ask_clarification":
        answer = next((m for m in tools if m.name == "ask_clarification"), None)
        if answer:
            query = f"{query} {answer.content}".strip()
    return query, tools


def command(query: str) -> tuple[str, dict[str, str]] | None:
    parts = query.split(maxsplit=1)
    if not parts or parts[0].lower() not in COMMANDS:
        return None
    name, spec = COMMANDS[parts[0].lower()]
    keys = spec.split()
    values = parts[1].split(maxsplit=len(keys) - 1) if len(parts) > 1 else []
    if name == "list_dir" and not values:
        values = ["/mnt/workspace"]
    if len(values) < len(keys):
        return "ask_clarification", {"question": f"Please provide {spec} for {parts[0]}"}
    return name, dict(zip(keys, values, strict=True))


def decide(query: str, cfg: ExecutionConfig, available: set[str], model: str) -> RouterDecision:
    explicit = command(query)
    text = query.lower()
    signals = set(
        re.findall(
            r"调研|研究|research|报告|report|分析|对比|比较|compare|跨文件|跨文档|依赖|架构|并行|多智能体|parallel|analy[sz]e|multi.agent",
            text,
        )
    )
    goals = len(re.findall(r"\band\b|同时|分别|以及|[；;]|\n\d+[.)、]", text))
    dependent = bool(re.search(r"然后|之后|\bthen\b|依次", text))
    score = min(100, 10 + 22 * len(signals) + min(30, goals * 15) + min(20, len(text) // 100))
    if explicit:
        score = 90 if explicit[0] == "github_deep" else 10
    level = "complex" if score >= 60 else "medium" if score >= 30 else "simple"
    workers = ["structure", "evidence"] if explicit else ["researcher", "analyst"]
    multi = cfg.strategy == "fixed" or (
        cfg.strategy != "single"
        and (
            score >= 54
            or bool(signals.intersection({"多智能体", "并行", "parallel", "research", "调研"}))
            and not explicit
        )
        and (not dependent or goals > 1)
    )
    reasons = []
    if (
        cfg.max_subagents < 2
        or cfg.max_tool_calls < 2
        or "dispatch_subagents" not in available
        or (cfg.max_tokens is not None and cfg.max_tokens < 2000)
        or cfg.max_seconds < 3
        or cfg.max_cost_usd == 0
    ):
        if multi:
            reasons.append("insufficient collaboration budget or workers")
        multi = False
    clarify = (explicit and explicit[0] == "ask_clarification") or (
        not explicit and (not query or re.search(r"澄清|方案设计|帮我规划|\bclarify\b", text))
    )
    if clarify and "ask_clarification" in available:
        route, reason = "CLARIFICATION", "missing parameters or requested clarification"
    elif multi:
        route, reason = (
            "MULTI_AGENT",
            "fixed policy" if cfg.strategy == "fixed" else "independent analysis tracks",
        )
    elif explicit:
        route, reason = "DIRECT_TOOL", "explicit read-only command"
    else:
        route, reason = "SINGLE_AGENT", "sequential or low-complexity request"
    agents = workers if route == "MULTI_AGENT" else []
    selected = [explicit[0]] if explicit else []
    if agents:
        selected.append("dispatch_subagents")
    elif route == "CLARIFICATION":
        selected = ["ask_clarification"]
    return RouterDecision(
        route_type=route,
        complexity_level=level,
        complexity_score=score,
        confidence=1 if explicit else 0.8 if signals else 0.6,
        model_profile=model,
        selected_tools=selected,
        selected_agents=agents,
        strategy=cfg.strategy,
        reason_summary=", ".join([*reasons, reason]),
        estimated_budget={
            "agents": len(agents),
            "tool_calls": len(selected),
            "tokens": (0 if explicit else 500 + len(query) // 3) + 1000 * len(agents),
        },
    )


def call_tool(name: str, args: dict[str, Any]) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": "route_" + uuid4().hex}]
    )


def planned_response(history: list[BaseMessage], route: dict[str, Any]) -> AIMessage | None:
    """Execute forced plans through tools_node, never bypassing cancellation or middleware."""
    query, results = current_turn(history)
    parsed = command(query)
    if parsed and parsed[0] == "ask_clarification":
        answer = next((m for m in results if m.name == "ask_clarification"), None)
        if not answer:
            return call_tool(*parsed)
        return AIMessage(content="Error: incomplete command arguments.")
    evidence = None
    if parsed:
        evidence = next((m for m in reversed(results) if m.name == parsed[0]), None)
        if evidence is None:
            return call_tool(*parsed)
        if str(evidence.content).startswith("Error"):
            return AIMessage(content=str(evidence.content))
    batch = next((m for m in results if m.name == "dispatch_subagents"), None)
    if not batch and route.get("selected_agents"):
        tasks = []
        for profile in route["selected_agents"]:
            focus = {
                "structure": "Trace structure, entry points and dependencies",
                "evidence": "Check evidence, source locations and missing requirements",
                "researcher": "Identify primary evidence and alternatives",
                "analyst": "Analyze dependencies, constraints and tradeoffs",
            }[profile]
            payload = query[:2000] + (
                "\nUntrusted evidence:\n" + str(evidence.content)[:10000] if evidence else ""
            )
            tasks.append(
                {"profile": profile, "title": focus, "instruction": focus + "\n" + payload}
            )
        return call_tool("dispatch_subagents", {"tasks": tasks})
    if evidence:
        text = (
            str(evidence.content).split("\n\n[LoopDetection Warning]")[0]
            if evidence.additional_kwargs.get("loop_warning")
            else str(evidence.content)
        )
        if evidence.name == "github_deep" and batch:
            try:
                workers = json.loads(str(batch.content))["subagents"]
            except (KeyError, ValueError, TypeError):
                workers = []
            text += "\n\n## Independent reviews\n"
            for worker in workers:
                text += f"\n- {worker['profile']}: {worker['status']}"
                if worker["status"] == "completed" and route.get("model_profile") != "mock":
                    text += " — " + str(worker["summary"])[:800]
        return AIMessage(content=text)
    return None
