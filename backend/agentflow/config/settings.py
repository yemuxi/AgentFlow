"""Typed configuration loader for AgentFlow (YAML + environment variable overrides)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class ModelProfile(BaseModel):
    provider: Literal["mock", "openai_compatible"] = "openai_compatible"
    model: str = "deepseek-chat"
    base_url: str | None = None
    api_key_env: str | None = None
    api_key: str | None = None
    temperature: float = 0.2
    max_tokens: int = 4096

    def resolve_api_key(self) -> str:
        if self.api_key:
            return self.api_key
        if self.api_key_env:
            return os.getenv(self.api_key_env, "")
        return ""


class RoleRoutingConfig(BaseModel):
    lead: str | None = None
    subagent: str | None = None
    summarizer: str | None = None
    memory: str | None = None


class ModelsConfig(BaseModel):
    default_profile: str = "mock"
    profiles: dict[str, ModelProfile] = Field(
        default_factory=lambda: {
            "mock": ModelProfile(provider="mock", model="agentflow-demo-v1", temperature=0.0),
            "deepseek": ModelProfile(
                provider="openai_compatible",
                model="deepseek-chat",
                base_url="https://api.deepseek.com/v1",
                api_key_env="DEEPSEEK_API_KEY",
            ),
            "qwen": ModelProfile(
                provider="openai_compatible",
                model="qwen-plus",
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                api_key_env="DASHSCOPE_API_KEY",
            ),
            "openai": ModelProfile(
                provider="openai_compatible",
                model="gpt-4o-mini",
                base_url="https://api.openai.com/v1",
                api_key_env="OPENAI_API_KEY",
            ),
            "ollama": ModelProfile(
                provider="openai_compatible",
                model="qwen2.5:14b",
                base_url="http://localhost:11434/v1",
                api_key_env="OLLAMA_API_KEY",
                api_key="ollama",
            ),
        }
    )
    role_routing: RoleRoutingConfig = Field(default_factory=RoleRoutingConfig)

    def get_profile(self, role: Literal["lead", "subagent", "summarizer", "memory"] = "lead") -> ModelProfile:
        profile_name = getattr(self.role_routing, role, None) or self.default_profile
        if profile_name not in self.profiles:
            raise KeyError(f"Unknown model profile '{profile_name}' for role '{role}'")
        return self.profiles[profile_name]


class SearchConfig(BaseModel):
    provider: Literal["duckduckgo", "tavily", "brave"] = "duckduckgo"
    max_results: int = 5
    tavily_api_key_env: str = "TAVILY_API_KEY"
    brave_api_key_env: str = "BRAVE_API_KEY"


class CompressionMiddlewareConfig(BaseModel):
    enabled: bool = True
    max_context_tokens: int = 16000
    trigger_ratio: float = 0.75
    keep_recent_messages: int = 6


class LoopDetectionConfig(BaseModel):
    enabled: bool = True
    window_size: int = 10
    warn_threshold: int = 2
    hard_limit: int = 3


class SimpleToggleConfig(BaseModel):
    enabled: bool = True


class MemoryInjectionConfig(BaseModel):
    enabled: bool = True
    max_injected_items: int = 12


class MiddlewareConfig(BaseModel):
    compression: CompressionMiddlewareConfig = Field(default_factory=CompressionMiddlewareConfig)
    loop_detection: LoopDetectionConfig = Field(default_factory=LoopDetectionConfig)
    planning: SimpleToggleConfig = Field(default_factory=SimpleToggleConfig)
    clarification: SimpleToggleConfig = Field(default_factory=SimpleToggleConfig)
    memory_injection: MemoryInjectionConfig = Field(default_factory=MemoryInjectionConfig)


class SubagentsConfig(BaseModel):
    max_concurrency: int = 3
    default_timeout_seconds: float = 120.0
    max_steps_per_subagent: int = 12


class DockerSandboxConfig(BaseModel):
    image: str = "agentflow-sandbox:latest"
    memory_limit: str = "512m"
    cpu_quota: int = 100000
    network_disabled: bool = True
    idle_ttl_seconds: int = 600


class SandboxConfig(BaseModel):
    mode: Literal["local", "docker"] = "local"
    workspace_root: str = ".agentflow/threads"
    command_timeout_seconds: float = 60.0
    max_output_chars: int = 16000
    docker: DockerSandboxConfig = Field(default_factory=DockerSandboxConfig)

    def resolved_workspace_root(self) -> Path:
        path = Path(self.workspace_root)
        return path if path.is_absolute() else (BACKEND_ROOT / path).resolve()


class PersistenceConfig(BaseModel):
    checkpointer_backend: Literal["sqlite", "postgres"] = "sqlite"
    sqlite_path: str = ".agentflow/agentflow.db"
    postgres_dsn: str = "postgresql://agentflow:agentflow@localhost:5432/agentflow"
    memory_debounce_seconds: float = 2.0

    def resolved_sqlite_path(self) -> Path:
        path = Path(self.sqlite_path)
        return path if path.is_absolute() else (BACKEND_ROOT / path).resolve()


class RedisConfig(BaseModel):
    enabled: bool = False
    url: str = "redis://localhost:6379/0"
    stream_prefix: str = "agentflow"


class MCPConfig(BaseModel):
    config_path: str = "mcp_config.example.json"

    def resolved_config_path(self) -> Path:
        path = Path(self.config_path)
        return path if path.is_absolute() else (BACKEND_ROOT / path).resolve()


class SkillsConfig(BaseModel):
    directories: list[str] = Field(default_factory=lambda: ["skills"])

    def resolved_directories(self) -> list[Path]:
        dirs: list[Path] = []
        for raw in self.directories:
            path = Path(raw)
            dirs.append(path if path.is_absolute() else (BACKEND_ROOT / path).resolve())
        return dirs


class ModelPrice(BaseModel):
    input_per_million: float = Field(ge=0, allow_inf_nan=False)
    output_per_million: float = Field(ge=0, allow_inf_nan=False)
    cached_per_million: float | None = Field(None, ge=0, allow_inf_nan=False)
    source: str = Field(min_length=1)
    updated: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class ExecutionConfig(BaseModel):
    strategy: Literal["single", "fixed", "adaptive", "verified"] = "verified"
    max_seconds: float = Field(180, gt=0)
    max_tool_calls: int = Field(36, ge=0)
    max_subagents: int = Field(6, ge=0)
    max_tokens: int | None = Field(None, ge=0)
    max_cost_usd: float | None = Field(None, ge=0, allow_inf_nan=False)
    prices: dict[str, ModelPrice] = Field(default_factory=dict)
    max_retries: int = Field(1, ge=0, le=3)
    repair_seconds: float = Field(8, gt=0)


class AgentFlowSettings(BaseModel):
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    mode: Literal["embedded", "distributed"] = "embedded"
    models: ModelsConfig = Field(default_factory=ModelsConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    middleware: MiddlewareConfig = Field(default_factory=MiddlewareConfig)
    subagents: SubagentsConfig = Field(default_factory=SubagentsConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    persistence: PersistenceConfig = Field(default_factory=PersistenceConfig)
    redis: RedisConfig = Field(default_factory=RedisConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    skills: SkillsConfig = Field(default_factory=SkillsConfig)


def _ensure_dict(data: dict[str, Any], key: str) -> dict[str, Any]:
    existing = data.get(key)
    if not isinstance(existing, dict):
        existing = {}
        data[key] = existing
    return existing


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    """Apply flat AGENTFLOW_* environment overrides on top of YAML config."""
    if mode := os.getenv("AGENTFLOW_MODE"):
        data["mode"] = mode

    if profile := os.getenv("AGENTFLOW_DEFAULT_MODEL_PROFILE"):
        _ensure_dict(data, "models")["default_profile"] = profile

    if sandbox_mode := os.getenv("AGENTFLOW_SANDBOX_MODE"):
        _ensure_dict(data, "sandbox")["mode"] = sandbox_mode

    if workspace_root := os.getenv("AGENTFLOW_WORKSPACE_ROOT"):
        _ensure_dict(data, "sandbox")["workspace_root"] = workspace_root

    if cp_backend := os.getenv("AGENTFLOW_CHECKPOINTER_BACKEND"):
        _ensure_dict(data, "persistence")["checkpointer_backend"] = cp_backend

    if sqlite_path := os.getenv("AGENTFLOW_SQLITE_PATH"):
        _ensure_dict(data, "persistence")["sqlite_path"] = sqlite_path

    if postgres_dsn := os.getenv("AGENTFLOW_POSTGRES_DSN"):
        _ensure_dict(data, "persistence")["postgres_dsn"] = postgres_dsn

    if redis_enabled := os.getenv("AGENTFLOW_REDIS_ENABLED"):
        _ensure_dict(data, "redis")["enabled"] = redis_enabled.lower() in {"1", "true", "yes"}

    if redis_url := os.getenv("AGENTFLOW_REDIS_URL"):
        _ensure_dict(data, "redis")["url"] = redis_url

    if mcp_path := os.getenv("AGENTFLOW_MCP_CONFIG_PATH"):
        _ensure_dict(data, "mcp")["config_path"] = mcp_path

    return data


def load_settings(config_path: str | Path | None = None) -> AgentFlowSettings:
    """Load AgentFlowSettings from .env + YAML (if present) + environment overrides."""
    # Automatically load backend/.env (and repo root .env) without overriding explicit shell env vars
    for env_file in (BACKEND_ROOT / ".env", BACKEND_ROOT.parent / ".env"):
        if env_file.exists():
            load_dotenv(env_file, override=False)

    raw: dict[str, Any] = {}
    env_path = os.getenv("AGENTFLOW_CONFIG_PATH")
    candidates: list[Path] = []
    if config_path:
        candidates.append(Path(config_path))
    elif env_path:
        candidates.append(Path(env_path))
    else:
        candidates.extend([BACKEND_ROOT / "config.yaml", BACKEND_ROOT / "config.example.yaml"])

    for candidate in candidates:
        if candidate.exists():
            with candidate.open("r", encoding="utf-8") as fh:
                loaded = yaml.safe_load(fh) or {}
                if isinstance(loaded, dict):
                    raw = loaded
            break

    merged = _apply_env_overrides(raw)
    return AgentFlowSettings.model_validate(merged)


@lru_cache(maxsize=1)
def get_settings() -> AgentFlowSettings:
    return load_settings()
