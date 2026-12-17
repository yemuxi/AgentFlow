"""In-memory asyncio EventBus for zero-dependency local/embedded mode and testing."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from collections.abc import AsyncIterator

from agentflow.bus.base import EventBus
from agentflow.events import AgentEvent, EngineCommand


class InMemoryEventBus(EventBus):
    """Lightweight in-process EventBus backed by asyncio queues and ring buffers."""

    def __init__(self, history_size: int = 500) -> None:
        self._history_size = history_size
        self._commands: asyncio.Queue[EngineCommand | None] = asyncio.Queue()
        self._subscribers: dict[str, set[asyncio.Queue[AgentEvent | None]]] = defaultdict(set)
        self._history: dict[str, deque[AgentEvent]] = defaultdict(
            lambda: deque(maxlen=self._history_size)
        )
        self._closed = False

    async def connect(self) -> None:
        self._closed = False

    async def close(self) -> None:
        self._closed = True
        await self._commands.put(None)
        for queues in list(self._subscribers.values()):
            for q in list(queues):
                await q.put(None)

    async def publish_command(self, command: EngineCommand) -> None:
        if self._closed:
            raise RuntimeError("EventBus is closed")
        await self._commands.put(command)

    async def consume_commands(self) -> AsyncIterator[EngineCommand]:
        while not self._closed:
            cmd = await self._commands.get()
            if cmd is None:
                break
            yield cmd

    async def publish_event(self, event: AgentEvent) -> None:
        self._history[event.thread_id].append(event)
        for q in list(self._subscribers.get(event.thread_id, ())):
            await q.put(event)

    async def subscribe_events(
        self, thread_id: str, *, replay_history: bool = False
    ) -> AsyncIterator[AgentEvent]:
        if self._closed:
            return
        q: asyncio.Queue[AgentEvent | None] = asyncio.Queue()
        if replay_history:
            for past in list(self._history.get(thread_id, ())):
                q.put_nowait(past)
        self._subscribers[thread_id].add(q)
        try:
            while not self._closed:
                event = await q.get()
                if event is None:
                    break
                yield event
        finally:
            subs = self._subscribers.get(thread_id)
            if subs is not None:
                subs.discard(q)
                if not subs:
                    self._subscribers.pop(thread_id, None)

    async def get_recent_events(self, thread_id: str, limit: int = 200) -> list[AgentEvent]:
        limit = max(1, int(limit))
        items = list(self._history.get(thread_id, ()))
        return items[-limit:]
