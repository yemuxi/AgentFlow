"""Static source samples only. No imports or evaluation of repository code."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from agentflow.rag.loaders import boundaries

PRIORITY = (
    "main",
    "__main__",
    "index",
    "app",
    "server",
    "cli",
    "router",
    "runner",
    "graph",
    "manager",
    "client",
    "service",
    "api",
    "core",
    "__init__",
)
CONFIG = {
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "dockerfile",
    "docker-compose.yml",
    "tsconfig.json",
    "vite.config.ts",
    "setup.py",
    "setup.cfg",
}
SKIP = {
    "node_modules",
    "dist",
    "vendor",
    "build",
    "target",
    "generated",
    "coverage",
    "__pycache__",
    "venv",
    "site-packages",
    "fixtures",
    "migrations",
    "tests",
    "test",
    "__tests__",
    "out",
}


def priority(path: str):
    p = PurePosixPath(path)
    stem = p.stem.lower()
    index = PRIORITY.index(stem) if stem in PRIORITY else len(PRIORITY)
    group = 0 if p.name.lower() in CONFIG else 1 if index < len(PRIORITY) else 2
    return group, index, len(p.parts), path


def inventory(tree: list[dict]) -> list[dict]:
    selected = []
    for row in tree[:10000]:
        path = row.get("path", "")
        p = PurePosixPath(path)
        if (
            row.get("type") != "blob"
            or row.get("mode") not in ("100644", "100755")
            or not 0 < row.get("size", 0) <= 96000
            or not re.fullmatch("[a-f0-9]{40}", row.get("sha", ""))
            or not re.fullmatch(r"[\w./@+-]{1,220}", path)
            or path.startswith("/")
            or any(part.startswith(".") or part.lower() in SKIP for part in p.parts)
            or len(p.parts) > 9
            or ".min." in path
            or ".d.ts" in path
            or (
                p.suffix.lower() not in {".py", ".ts", ".js", ".tsx", ".jsx", ".md"}
                and p.name.lower() not in CONFIG
            )
        ):
            continue
        selected.append(row)
    ordered = sorted(selected, key=lambda row: priority(row["path"]))
    configs = [r for r in ordered if PurePosixPath(r["path"]).name.lower() in CONFIG]
    readmes = [r for r in ordered if PurePosixPath(r["path"]).name.lower() == "readme.md"]
    code = [r for r in ordered if r not in configs and not r["path"].endswith(".md")]
    return readmes[:1] + configs[:3] + code[:10]


@dataclass
class Module:
    path: str
    imports: list[str] = field(default_factory=list)
    symbols: list[tuple[int, str, str]] = field(default_factory=list)
    calls: list[tuple[int, str, str]] = field(default_factory=list)
    note: str = ""


class Visitor(ast.NodeVisitor):
    def __init__(self, module):
        self.module = module
        self.scope = []

    def visit_Import(self, node):
        self.module.imports.extend(item.name for item in node.names)

    def visit_ImportFrom(self, node):
        self.module.imports.append("." * node.level + (node.module or node.names[0].name))

    def visit_FunctionDef(self, node):
        doc = ast.get_docstring(node) or ""
        self.module.symbols.append((node.lineno, node.name, doc.split("\n")[0][:100]))
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Call(self, node):
        if self.scope and isinstance(node.func, (ast.Name, ast.Attribute)):
            callee = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            if callee not in {
                "str",
                "dict",
                "list",
                "len",
                "get",
                "append",
                "isinstance",
                "bool",
                "int",
                "set",
                "tuple",
            }:
                self.module.calls.append((node.lineno, self.scope[-1], callee))
        self.generic_visit(node)


def inspect(path: str, text: str) -> Module:
    module = Module(path)
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".py":
        try:
            Visitor(module).visit(ast.parse(text))
        except (RecursionError, SyntaxError, ValueError):
            module.note = "Python AST unavailable"
    elif suffix in {".js", ".ts", ".jsx", ".tsx"}:
        module.note = "JS/TS lexical candidates"
        starts = boundaries(path, text)
        module.symbols = [(idx + 1, symbol, "") for idx, symbol in starts.items()]
        scope = None
        for idx, line in enumerate(text.splitlines()):
            if idx in starts:
                scope = starts[idx]
            for item in re.finditer(
                r"""(?:from\s+|import\s+|require\(\s*)['"]([\w@./+-]+)['"]""", line
            ):
                module.imports.append(item[1])
            if scope:
                for call in re.finditer(r"\b([a-zA-Z_$][\w$]*)\s*\(", line):
                    if call[1] not in {scope, "if", "for", "switch", "while", "catch"}:
                        module.calls.append((idx + 1, scope, call[1]))
    return module
