"""Progressive-disclosure Skills registry scanning SKILL.md files (YAML frontmatter + Markdown)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

import yaml
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class SkillMetadata(BaseModel):
    """Compact skill metadata injected into the agent system prompt catalog."""

    name: str
    description: str
    version: str = "1.0.0"
    tags: list[str] = Field(default_factory=list)
    enabled: bool = True
    source_path: str = ""


class SkillDocument(BaseModel):
    """Full parsed SKILL.md document containing both metadata and markdown instructions."""

    metadata: SkillMetadata
    body: str

    @property
    def name(self) -> str:
        return self.metadata.name

    @property
    def description(self) -> str:
        return self.metadata.description

    @property
    def enabled(self) -> bool:
        return self.metadata.enabled


class _LoadSkillInput(BaseModel):
    skill_name: str = Field(
        description="Exact name of the skill from the Available Skills catalog to load."
    )


def _parse_skill_file(skill_file: Path, base_dir: Path | None = None) -> SkillDocument:
    """Parse a SKILL.md file with optional YAML frontmatter delimited by exact '---' lines."""
    raw_text = skill_file.read_text(encoding="utf-8")
    frontmatter: dict[str, object] = {}

    normalized = raw_text.lstrip("\ufeff")
    lines = normalized.splitlines()
    if lines and lines[0].strip() == "---":
        end_idx: int | None = None
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is not None:
            yaml_block = "\n".join(lines[1:end_idx])
            loaded = yaml.safe_load(yaml_block) or {}
            if isinstance(loaded, dict):
                frontmatter = loaded
            body = "\n".join(lines[end_idx + 1 :]).strip()
        else:
            body = normalized.strip()
    else:
        body = normalized.strip()

    default_name = skill_file.parent.name
    tags_raw = frontmatter.get("tags", [])
    tags = [str(t) for t in tags_raw] if isinstance(tags_raw, list) else []

    if base_dir is not None:
        try:
            display_path = skill_file.resolve().relative_to(base_dir.resolve()).as_posix()
        except ValueError:
            display_path = f"{skill_file.parent.name}/{skill_file.name}"
    else:
        display_path = f"{skill_file.parent.name}/{skill_file.name}"

    metadata = SkillMetadata(
        name=str(frontmatter.get("name") or default_name).strip(),
        description=str(
            frontmatter.get("description") or f"Skill instructions for {default_name}."
        ).strip(),
        version=str(frontmatter.get("version") or "1.0.0").strip(),
        tags=tags,
        enabled=bool(frontmatter.get("enabled", True)),
        source_path=display_path,
    )
    return SkillDocument(metadata=metadata, body=body)


class SkillsRegistry:
    """Scans configured directories for `*/SKILL.md` and exposes progressive-disclosure loading."""

    def __init__(self, directories: list[str | Path]) -> None:
        self.directories: list[Path] = [Path(d) for d in directories]
        self._lock = threading.RLock()
        self._skills: dict[str, SkillDocument] = {}
        self._enabled_overrides: dict[str, bool] = {}
        self.reload()

    def reload(self) -> list[SkillMetadata]:
        """Rescan all configured skill directories for `*/SKILL.md` files."""
        discovered: dict[str, SkillDocument] = {}

        for directory in self.directories:
            if not directory.exists() or not directory.is_dir():
                continue
            for skill_file in sorted(directory.glob("*/SKILL.md")):
                if skill_file.parent.name.startswith("."):
                    continue
                try:
                    doc = _parse_skill_file(skill_file, base_dir=directory)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to parse skill file %s: %s", skill_file, exc)
                    continue
                discovered[doc.metadata.name] = doc

        with self._lock:
            for name, doc in discovered.items():
                if name in self._enabled_overrides:
                    doc.metadata.enabled = self._enabled_overrides[name]
            self._skills = discovered
            return [doc.metadata.model_copy() for doc in self._skills.values()]

    def list_skills(self, *, enabled_only: bool = False) -> list[SkillMetadata]:
        """Return metadata for all loaded skills (or only enabled skills)."""
        with self._lock:
            items = [
                doc.metadata.model_copy()
                for doc in self._skills.values()
                if not enabled_only or doc.metadata.enabled
            ]
        items.sort(key=lambda m: m.name)
        return items

    def get_skill(self, name: str) -> SkillDocument | None:
        """Return the full SkillDocument by name, or None if not found."""
        with self._lock:
            doc = self._skills.get(name)
            return doc.model_copy(deep=True) if doc is not None else None

    def toggle_skill(self, name: str, enabled: bool) -> SkillMetadata:
        """Enable or disable a skill by name and return its updated metadata."""
        with self._lock:
            doc = self._skills.get(name)
            if doc is None:
                raise KeyError(f"Unknown skill: '{name}'")
            doc.metadata.enabled = bool(enabled)
            self._enabled_overrides[name] = bool(enabled)
            return doc.metadata.model_copy()

    def render_prompt_catalog(self) -> str:
        """Render a compact metadata-only catalog for system prompt progressive disclosure.

        Only skill names, descriptions, and tags are included; full markdown instructions are
        deliberately omitted until the agent explicitly invokes `load_skill`.
        """
        enabled_skills = self.list_skills(enabled_only=True)
        if not enabled_skills:
            return ""

        lines = [
            "## Available Skills (Progressive Disclosure)",
            "Call `load_skill(skill_name)` ONLY when a task matches a skill below to load its detailed workflow:",
        ]
        for meta in enabled_skills:
            tag_suffix = f" [tags: {', '.join(meta.tags)}]" if meta.tags else ""
            lines.append(f"- **{meta.name}**: {meta.description}{tag_suffix}")
        return "\n".join(lines)

    def build_load_skill_tool(
        self,
        on_skill_loaded: Callable[[SkillMetadata], None] | None = None,
    ) -> BaseTool:
        """Build the `load_skill(skill_name)` LangChain tool for on-demand skill loading."""

        def _load_skill(skill_name: str) -> str:
            cleaned = skill_name.strip()
            doc = self.get_skill(cleaned)
            if doc is None:
                available = (
                    ", ".join(m.name for m in self.list_skills(enabled_only=True)) or "none"
                )
                return f"Error: Skill '{cleaned}' not found. Available enabled skills: {available}"
            if not doc.metadata.enabled:
                available = (
                    ", ".join(m.name for m in self.list_skills(enabled_only=True)) or "none"
                )
                return (
                    f"Error: Skill '{cleaned}' is currently disabled. "
                    f"Available enabled skills: {available}"
                )

            if on_skill_loaded is not None:
                on_skill_loaded(doc.metadata)

            return (
                f"# Skill Loaded: {doc.metadata.name} (v{doc.metadata.version})\n"
                f"Description: {doc.metadata.description}\n\n"
                f"{doc.body}"
            )

        return StructuredTool.from_function(
            func=_load_skill,
            name="load_skill",
            description=(
                "Load the full workflow instructions for an enabled skill by name. "
                "Use this when the user task matches a skill listed in the Available Skills catalog."
            ),
            args_schema=_LoadSkillInput,
        )
