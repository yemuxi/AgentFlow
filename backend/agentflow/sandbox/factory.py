"""Factory for instantiating configured SandboxProvider implementations."""

from __future__ import annotations

from agentflow.config.settings import AgentFlowSettings
from agentflow.sandbox.base import SandboxProvider
from agentflow.sandbox.docker_sandbox import DockerSandbox
from agentflow.sandbox.local import LocalSandbox


def create_sandbox(settings: AgentFlowSettings) -> SandboxProvider:
    """Create a LocalSandbox or DockerSandbox based on `settings.sandbox.mode`."""
    sandbox_cfg = settings.sandbox
    workspace_root = sandbox_cfg.resolved_workspace_root()

    if sandbox_cfg.mode == "local":
        return LocalSandbox(
            workspace_root=workspace_root,
            command_timeout_seconds=sandbox_cfg.command_timeout_seconds,
            max_output_chars=sandbox_cfg.max_output_chars,
        )

    if sandbox_cfg.mode == "docker":
        docker_cfg = sandbox_cfg.docker
        return DockerSandbox(
            workspace_root=workspace_root,
            image=docker_cfg.image,
            memory_limit=docker_cfg.memory_limit,
            cpu_quota=docker_cfg.cpu_quota,
            network_disabled=docker_cfg.network_disabled,
            idle_ttl_seconds=docker_cfg.idle_ttl_seconds,
            command_timeout_seconds=sandbox_cfg.command_timeout_seconds,
            max_output_chars=sandbox_cfg.max_output_chars,
        )

    raise ValueError(f"Unsupported sandbox mode: '{sandbox_cfg.mode}'")
