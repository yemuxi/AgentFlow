"""Multi-model factory supporting OpenAI-compatible providers (DeepSeek/Qwen/OpenAI/Ollama) + Mock."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlparse

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from agentflow.config.settings import AgentFlowSettings, ModelProfile
from agentflow.models.mock_llm import MockDemoChatModel

ModelRole = Literal["lead", "subagent", "summarizer", "memory"]

_LOCAL_MODEL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama"})


def is_local_model_url(base_url: str | None) -> bool:
    """Return True if base_url points to a local/self-hosted OpenAI-compatible server (e.g. Ollama)."""
    if not base_url:
        return False
    try:
        host = (urlparse(base_url).hostname or "").lower()
    except ValueError:
        return False
    return host in _LOCAL_MODEL_HOSTS


def create_chat_model(
    settings: AgentFlowSettings,
    *,
    role: ModelRole = "lead",
    profile_override: str | None = None,
    streaming: bool = True,
    timeout: float | None = None,
) -> BaseChatModel:
    """Instantiate a ChatModel for the given role or explicit profile override."""
    if profile_override:
        if profile_override not in settings.models.profiles:
            raise KeyError(f"Unknown model profile: {profile_override}")
        profile: ModelProfile = settings.models.profiles[profile_override]
    else:
        profile = settings.models.get_profile(role)

    if profile.provider == "mock":
        return MockDemoChatModel(model_name=profile.model)

    api_key = profile.resolve_api_key()
    if not api_key and is_local_model_url(profile.base_url):
        api_key = "ollama"
    if not api_key:
        raise ValueError(
            f"API key missing for model profile '{profile.model}'. "
            f"Set environment variable '{profile.api_key_env}' or switch default_profile to 'mock'."
        )

    effective_timeout = (
        timeout
        if timeout is not None
        else (settings.subagents.default_timeout_seconds if role == "subagent" else 120.0)
    )

    return ChatOpenAI(
        model=profile.model,
        api_key=api_key,
        base_url=profile.base_url,
        temperature=profile.temperature,
        max_tokens=profile.max_tokens,
        streaming=streaming,
        timeout=effective_timeout,
    )
