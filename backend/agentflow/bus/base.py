"""Abstract EventBus decoupling FastAPI Gateway from Agent Execution Engine."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from agentflow.events import AgentEvent, EngineCommand


class EventBus(ABC):
    """Bidirectional bus: Gateway publishes commands & subscribes to events; Engine does the inverse."""

    @abstractmethod
    async def connect(self) -> None:
        """Initialize underlying connections if needed."""

    @abstractmethod
    async def close(self) -> None:
        """Gracefully close connections and wake waiting subscribers."""

    @abstractmethod
    async def publish_command(self, command: EngineCommand) -> None:
        """Enqueue a command from Gateway for the Engine worker."""

    @abstractmethod
    async def consume_commands(self) -> AsyncIterator[EngineCommand]:
        """Yield commands for the Engine worker to process."""
        yield  # pragma: no cover

    @abstractmethod
    async def publish_event(self, event: AgentEvent) -> None:
        """Emit an AgentEvent from Engine to all subscribers of event.thread_id."""

    @abstractmethod
    async def subscribe_events(
        self, thread_id: str, *, replay_history: bool = False
    ) -> AsyncIterator[AgentEvent]:
        """Yield AgentEvents for a given thread_id."""
        yield  # pragma: no cover

    @abstractmethod
    async def get_recent_events(self, thread_id: str, limit: int = 200) -> list[AgentEvent]:
        """Return buffered recent events for a thread (for reconnects / inspection)."""
