"""Independent deterministic checks. No engine-provided pass flag is trusted."""

import json
import re
from decimal import Decimal, InvalidOperation

from .dataset import FIXTURES, Task


def check_answer(task: Task, answer: str, outcome: dict) -> bool:
    rule, expected = task.scoring_method, task.expected_output
    value = answer.strip()
    try:
        if rule == "file":
            return value == (FIXTURES / expected).read_text(encoding="utf8").strip()
        if rule == "number":
            return bool(re.fullmatch(r"[-+]?\d+(?:\.\d+)?", value)) and Decimal(
                value
            ) == Decimal(str(expected))
        if rule == "json":
            return json.dumps(json.loads(value), sort_keys=True) == json.dumps(
                expected, sort_keys=True
            )
        if rule == "listing":
            listing = json.loads(value)
            if not isinstance(listing, list):
                return False
            names = [entry["name"] for entry in listing]
            return all(n in names for n in expected) if expected else not names
        if rule in {"terms", "team_terms"}:
            # Do not count the prompt echoed by MockDemoChatModel or identifiers in URLs.
            body = re.sub(r"https?://\S+", "", value.replace(task.user_query, ""))
            return all(
                re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", body, re.IGNORECASE)
                for t in expected
            )
        if rule == "artifact":
            return outcome["artifact_text"] == expected
        if rule == "workflow":
            return (
                bool(outcome["artifact_text"])
                and expected in value
                and (
                    "update_plan" not in task.expected_tools or outcome["plan_complete"]
                )
                and ("load_skill" not in task.expected_tools or outcome["skill_loaded"])
            )
        if rule == "interrupt":
            return outcome["status"] == "interrupted" and outcome["asked"]
        if rule == "rejection":
            return outcome["tool_errors"] > 0 and value.startswith("Error:")
        if rule == "breaker":
            return outcome["breaker"] and bool(value)
    except (InvalidOperation, TypeError, ValueError, KeyError, RecursionError):
        return False
    raise ValueError(rule)


def score(task: Task, outcome: dict):
    answer = outcome["answer"]
    required, selected = set(task.expected_tools), set(outcome["tools"])
    citation = None
    if task.citation:
        links = re.findall(r"https://github\.com/[^\s)\]>]+#L\d+(?:-L\d+)?", answer)
        citation = links == [task.citation]
    correct = check_answer(task, answer, outcome)
    team_ok = task.category != "collaboration" or (
        len(outcome["workers"]) >= 2
        and all(w["status"] == "completed" for w in outcome["workers"])
    )
    failure = None
    if outcome["status"] not in {"completed", "partial", "interrupted"}:
        failure = outcome["status"]
    elif task.scoring_method != "interrupt" and outcome["status"] == "interrupted":
        failure = "unexpected_interrupt"
    elif outcome["status"] == "partial" and task.scoring_method not in {
        "rejection",
        "breaker",
    }:
        failure = "partial"
    elif not required <= selected:
        failure = "missing_tool"
    elif not team_ok:
        failure = "team"
    elif citation is False:
        failure = "citation"
    elif not correct:
        failure = "answer"
    return {
        "success": failure is None,
        "failure": failure,
        "correct": correct,
        "citation": citation,
        "tools_ok": required <= selected,
        "exact_tools": required == selected,
        "team_ok": team_ok,
    }
