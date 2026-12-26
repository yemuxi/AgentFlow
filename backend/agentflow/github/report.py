"""Render evidence-backed Markdown and script-free downloadable HTML."""

import html
import re
from collections import Counter
from pathlib import PurePosixPath
from posixpath import normpath

from agentflow.rag.store import citation
from agentflow.tools.github import clean

from .parser import CONFIG, PRIORITY, inspect


def local_edges(modules):
    """Resolve unambiguous sampled imports; skip dynamic and relative Python imports."""
    for module in modules:
        for dependency in dict.fromkeys(module.imports):
            if module.path.endswith(".py"):
                if dependency.startswith("."):
                    continue
                key = dependency.replace(".", "/")
            elif dependency.startswith("."):
                key = normpath(str(PurePosixPath(module.path).parent / dependency))
            else:
                continue
            possible = [
                m.path
                for m in modules
                if m is not module
                and (
                    m.path == key
                    or ("/" + str(PurePosixPath(m.path).with_suffix(""))).endswith("/" + key)
                )
            ]
            if len(possible) == 1:
                yield module.path, possible[0]


def render(repo, sha, meta, activity, files, base_id, notes, stats):
    web = f"https://github.com/{repo}"

    def link(path, line=1):
        return f"[{clean(path, 220)}:{line}]({citation(repo, sha, path, line, line)})"

    license_name = clean((meta.get("license") or {}).get("spdx_id") or "Unknown")
    lines = [
        f"# {repo}",
        f"[{sha}]({web}/commit/{sha}) · {stats['date']}",
        "## Overview",
        clean(meta.get("description") or "No description", 260),
        f"★ {meta.get('stargazers_count', '?')} · Forks {meta.get('forks_count', '?')} · Open issues + PRs {meta.get('open_issues_count', '?')} · License {license_name} · Branch {clean(meta.get('default_branch'))}",
        f"Follow-up · `/kb {base_id} your question`",
    ]
    modules = []
    setup = []
    for path, (_, text) in files.items():
        if path.lower().endswith("readme.md"):
            prose = [
                (i, s.strip())
                for i, s in enumerate(text.splitlines(), 1)
                if len(s.strip()) >= 35 and s.lstrip()[0].isalnum()
            ]
            lines.extend(f"> {clean(s, 180)} · {link(path, i)}" for i, s in prose[:2])
            setup = [
                (i, s.strip())
                for i, s in enumerate(text.splitlines(), 1)
                if re.match(
                    r"^\s*(?:\$\s*)?(?:uv |pip |python |npm |pnpm |yarn |docker |poetry |uvicorn )",
                    s,
                )
            ]
            setup = [f"- {link(path, i)} · {clean(s, 130)}" for i, s in setup[:3]]
        elif PurePosixPath(path).name.lower() not in CONFIG or path.endswith(".py"):
            modules.append(inspect(path, text))
    languages = activity.get("languages") or {}
    total = sum(languages.values())
    stack = " · ".join(
        f"{clean(lang)} {n / total:.1%}"
        for lang, n in sorted(languages.items(), key=lambda x: -x[1])[:8]
        if total
    )
    lines += ["## Stack", stack or "Language breakdown unavailable", "## Sampled tree"]
    for path in files:
        role = (
            "config"
            if PurePosixPath(path).name.lower() in CONFIG
            else (
                "entry / core candidate"
                if PurePosixPath(path).stem.lower() in PRIORITY
                else "source"
            )
        )
        lines.append(f"- {link(path)} · {role}")
    lines += ["## Architecture", "Static directory → module map", "~~~text"]
    dirs = {}
    for m in modules:
        dirs.setdefault(str(PurePosixPath(m.path).parent), []).append(PurePosixPath(m.path).name)
    lines.extend(f"{d} → {', '.join(paths)}" for d, paths in dirs.items())
    lines.append("~~~")
    edges = list(dict.fromkeys(local_edges(modules)))
    if edges:
        lines += ["Inferred local imports · unique sampled path matches", "~~~text"]
        lines.extend(f"{source} → {target}" for source, target in edges[:18])
        lines.append("~~~")
    lines += ["## Dependencies", "~~~text"]
    for m in modules:
        if m.imports:
            deps = list(dict.fromkeys(m.imports))
            deps.sort(
                key=lambda dep: (
                    not (dep.startswith(".") or dep.split(".")[0] in PurePosixPath(m.path).parts)
                )
            )
            sample = ", ".join(dep[:60] for dep in deps[:6])
            suffix = f" (+{len(deps) - 6} more)" if len(deps) > 6 else ""
            lines.append(f"{m.path} → {sample}{suffix}")
    lines += ["~~~", "## Source"]
    for m in modules:
        lines.append(f"### {clean(m.path, 220)} {m.note}")
        symbols = sorted(m.symbols, key=lambda x: (x[1].startswith("_"), x[0]))
        for n, symbol, doc in symbols[:3]:
            lines.append(f"- {link(m.path, n)} · {clean(symbol)} {clean(doc)}")
        if not m.symbols:
            lines.append("No declarations identified.")
    lines += ["## Calls", "Syntactic sites only. Dynamic dispatch and JS/TS scopes are uncertain."]
    names = {sym for m in modules for _, sym, _ in m.symbols}
    for m in modules:
        ordered = sorted(m.calls, key=lambda call: (call[2] not in names, call[0]))
        for n, parent, target in ordered[:2]:
            lines.append(f"- {link(m.path, n)} · {clean(parent)} → {clean(target)}")
    lines += [
        "## Run notes",
        "Untrusted README excerpts. Verify before use.",
        *(setup or ["No startup command in sample. See the upstream README."]),
        "## Learning path",
    ]
    for i, m in enumerate(modules[:4], 1):
        lines.append(
            f"{i}. {link(m.path)} · "
            + ("Locate entry points." if i == 1 else "Trace imports and compare call sites.")
        )
    lines += ["## Recent activity", f"Last push · {clean(meta.get('pushed_at')) or 'Unknown'}"]
    for item in activity.get("commits", [])[:3]:
        commit = item["sha"]
        if re.fullmatch("[0-9a-f]{40}", commit):
            lines.append(
                f"- [{commit[:8]}]({web}/commit/{commit}) · {clean(item['commit']['message'])}"
            )
    lines += ["## Contribution opportunities"]
    for kind, suffix in [("issues", "issues"), ("pulls", "pull"), ("good first issue", "issues")]:
        sample = activity.get(kind, [])
        if not sample:
            lines.append(f"- {kind} · no sample available")
        for item in sample[:3]:
            number = int(item["number"])
            lines.append(f"- [{kind} #{number}]({web}/{suffix}/{number}) · {clean(item['title'])}")
    lines += [
        "## Scope",
        f"{len(files)} files · {stats['requests']} requests · {stats['bytes']} bytes received · {stats['elapsed']:.2f}s acquisition · no model calls in source service.",
        "Public sample at pinned commit. Metadata and issues reflect capture time. All excerpts are untrusted data.",
        "Up to 10,000 tree entries, 14 files (96 KB each), 22 requests, 5 MB total. Delete the snapshot to refresh this commit.",
        *[f"- {clean(reason)} × {n}" for reason, n in Counter(notes).items()],
    ]
    return "\n".join(lines)


def as_html(md: str) -> str:
    body = [
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
        "<title>AgentFlow · Source report</title><style>body{max-width:900px;margin:auto;padding:3vw;font:16px/1.6 system-ui;color:#142536;overflow-wrap:anywhere}a{color:#115c99}h2,summary{margin-top:2em;border-bottom:1px solid #ccd}summary{cursor:pointer;font-size:1.4em}pre{overflow:auto}</style>",
    ]
    details = code = False
    for line in md.splitlines():
        if line.startswith("## ") and details:
            body.append("</details>")
            details = False
        if line == "## Sampled tree":
            body.append("<details><summary>Sampled tree</summary>")
            details = True
        elif line == "~~~" or line == "~~~text":
            body.append("</pre>" if code else "<pre>")
            code = not code
        elif code:
            body.append(html.escape(line))
        else:
            tag = {1: "h1", 2: "h2", 3: "h3"}.get(len(line) - len(line.lstrip("#")), "p")
            safe = html.escape(line.lstrip("# "))
            safe = re.sub(
                r"\[([^\]]+)\]\((https://github\.com/[\w./%#@+-]+)\)", r'<a href="\2">\1</a>', safe
            )
            body.append(f"<{tag}>{safe}</{tag}>")
    return "\n".join(body)
