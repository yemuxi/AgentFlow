"""Bounded text extraction and source-line preserving chunks."""

from __future__ import annotations

import ast
import io
import itertools
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024
EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".md", ".txt", ".csv", ".json", ".pdf", ".docx"}


def _extract_pdf(raw: bytes) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted or len(reader.pages) > 80:
        raise ValueError("Unsupported PDF")
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text())
        if sum(map(len, pages)) > MAX_BYTES:
            raise ValueError("Too much text")
    return pages


def parse(name: str, data: bytes) -> list[str]:
    ext = Path(name).suffix.lower()
    if not re.fullmatch(r"[^\\/\x00-\x1f]{1,160}", name) or ext not in EXTENSIONS:
        raise ValueError("Unsupported filename or format")
    if len(data) > MAX_BYTES:
        raise ValueError("Upload exceeds 2 MiB")
    try:
        if ext == ".pdf":
            if not data.startswith(b"%PDF"):
                raise ValueError
            # Keep malformed PDFs outside gateway process and cap wall time.
            result = subprocess.run(
                [sys.executable, "-I", __file__],
                input=data,
                capture_output=True,
                check=True,
                timeout=12,
            )
            pages = json.loads(result.stdout)
        elif ext == ".docx":
            from defusedxml.ElementTree import fromstring

            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                info = archive.getinfo("word/document.xml")
                if info.file_size > 6 * MAX_BYTES:
                    raise ValueError
                root = fromstring(archive.read(info))
                pages = [
                    "\n".join(
                        "".join(t.text or "" for t in p.iterfind(".//{*}t"))
                        for p in root.iterfind(".//{*}p")
                    )
                ]
        else:
            pages = [data.decode("utf-8-sig")]
            if ext == ".json":
                json.loads(pages[0])
    except Exception as exc:
        raise ValueError("Unable to parse file within limits") from exc
    if (
        not any(s.strip() for s in pages)
        or any("\0" in s for s in pages)
        or sum(map(len, pages)) > MAX_BYTES
    ):
        raise ValueError("Empty, binary or oversized text")
    return pages


def boundaries(name: str, text: str) -> dict[int, str]:
    """Zero-indexed starts. Python AST, JS/TS declaration and Markdown heuristics."""
    ext = Path(name).suffix.lower()
    if ext == ".py":
        try:
            return {
                node.lineno - 1: node.name
                for node in ast.walk(ast.parse(text))
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            }
        except (ValueError, SyntaxError, RecursionError):
            return {}
    if ext == ".md":
        pattern = r"^#{1,6}\s+(.+)"
    elif ext in {".js", ".ts", ".jsx", ".tsx"}:
        pattern = r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:class|function|interface|const)\s+([\w$]+)"
    else:
        return {}
    return {
        i: m[1][:100] for i, line in enumerate(text.splitlines()) if (m := re.match(pattern, line))
    }


def chunks(name: str, pages: list[str]) -> list[dict]:
    out = []
    for page, text in enumerate(pages, 1):
        lines = text.splitlines()
        markers = {0: None, **boundaries(name, text)}
        starts = sorted(markers) + [len(lines)]
        for start, end in itertools.pairwise(starts):
            cursor = start
            while cursor < end:
                stop = cursor + 1
                size = len(lines[cursor])
                while stop < end and size + len(lines[stop]) + 1 <= 1400:
                    size += len(lines[stop]) + 1
                    stop += 1
                content = "\n".join(lines[cursor:stop])
                for i in range(0, len(content), 1400):
                    fragment = content[i : i + 1400]
                    if fragment.strip():
                        out.append(
                            {
                                "text": fragment,
                                "start": cursor + 1,
                                "end": stop,
                                "page": page if name.lower().endswith(".pdf") else None,
                                "symbol": markers[start],
                            }
                        )
                    if len(out) > 2000:
                        raise ValueError("Too many chunks")
                cursor = stop - 1 if stop < end and stop > cursor + 1 else stop
    if not out:
        raise ValueError("No indexable text")
    return out


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    print(json.dumps(_extract_pdf(sys.stdin.buffer.read(MAX_BYTES + 1))))
