"""Middleware injecting progressive-disclosure Skills catalog into the system prompt."""

from __future__ import annotations

from typing import Any

from agentflow.engine.middleware.base import AgentMiddleware, MiddlewareContext
from agentflow.engine.state import AgentState
from agentflow.events import EventType
from agentflow.skills.registry import SkillsRegistry


class SkillInjectionMiddleware(AgentMiddleware):
    """Injects compact `SkillsRegistry.render_prompt_catalog()` metadata into system prompt."""

    name: str = "skill_injection"
    priority: int = 30

    def __init__(
        self,
        skills_registry: SkillsRegistry | None = None,
        *,
        enabled: bool = True,
    ) -> None:
        self.skills_registry = skills_registry
        self.enabled = enabled

    async def before_agent(self, state: AgentState, ctx: MiddlewareContext) -> dict[str, Any]:
        if not self.enabled or self.skills_registry is None:
            return {}

        catalog = self.skills_registry.render_prompt_catalog()
        if not catalog:
            return {}

        ctx.system_prompt_parts.append(catalog)
        enabled_count = len(self.skills_registry.list_skills(enabled_only=True))
        await ctx.emit_event(
            EventType.MIDDLEWARE_EVENT,
            {
                "middleware": self.name,
                "action": "injected_skill_catalog",
                "skill_count": enabled_count,
            },
        )
        return {}
