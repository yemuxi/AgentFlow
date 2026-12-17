"""Redis Streams + Pub/Sub EventBus for distributed Gateway <-> Engine decoupling."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
from collections.abc import AsyncIterator
from uuid import uuid4

import redis.asyncio as aioredis
from pydantic import ValidationError

from agentflow.bus.base import EventBus
from agentflow.events import AgentEvent, EngineCommand

logger = logging.getLogger(__name__)


def _default_consumer_name() -> str:
    host = socket.gethostname().split(".")[0] or "worker"
    return f"{host}-{os.getpid()}-{uuid4().hex[:6]}"


class RedisEventBus(EventBus):
    """Distributed EventBus using Redis Streams for reliable command queues and Pub/Sub + Lists for SSE."""

    def __init__(
        self,
        redis_url: str,
        *,
        stream_prefix: str = "agentflow",
        consumer_group: str = "engine-workers",
        consumer_name: str | None = None,
        history_size: int = 500,
        connect_timeout: float = 2.0,
    ) -> None:
        self._redis_url = redis_url
        self._prefix = stream_prefix
        self._group = consumer_group
        self._consumer = consumer_name or _default_consumer_name()
        self._history_size = history_size
        self._connect_timeout = connect_timeout
        self._client: aioredis.Redis | None = None
        self._closed = False

    @property
    def _command_stream_key(self) -> str:
        return f"{self._prefix}:commands"

    def _event_channel(self, thread_id: str) -> str:
        return f"{self._prefix}:events:{thread_id}"

    def _event_history_key(self, thread_id: str) -> str:
        return f"{self._prefix}:history:{thread_id}"

    async def connect(self) -> None:
        if self._client is not None:
            return
        client = aioredis.from_url(
            self._redis_url,
            decode_responses=True,
            socket_connect_timeout=self._connect_timeout,
        )
        try:
            await client.ping()
            try:
                await client.xgroup_create(
                    name=self._command_stream_key,
                    groupname=self._group,
                    id="0",
                    mkstream=True,
                )
            except aioredis.ResponseError as exc:
                if "BUSYGROUP" not in str(exc):
                    raise
        except Exception:
            with contextlib.suppress(aioredis.RedisError, OSError, RuntimeError):
                await client.aclose()
            raise
        self._client = client
        self._closed = False

    async def close(self) -> None:
        self._closed = True
        client = self._client
        self._client = None
        if client is not None:
            with contextlib.suppress(aioredis.RedisError, OSError, RuntimeError):
                await client.aclose()

    def _ensure_client(self) -> aioredis.Redis:
        if self._client is None:
            raise RuntimeError("RedisEventBus is not connected. Call connect() first.")
        return self._client

    async def publish_command(self, command: EngineCommand) -> None:
        client = self._ensure_client()
        await client.xadd(
            self._command_stream_key,
            {"payload": command.model_dump_json()},
            maxlen=10000,
            approximate=True,
        )

    async def consume_commands(self) -> AsyncIterator[EngineCommand]:
        client = self._ensure_client()
        while not self._closed:
            try:
                entries = await client.xreadgroup(
                    groupname=self._group,
                    consumername=self._consumer,
                    streams={self._command_stream_key: ">"},
                    count=1,
                    block=1000,
                )
            except asyncio.CancelledError:
                break
            except (aioredis.RedisError, OSError, RuntimeError) as exc:
                if self._closed:
                    break
                logger.warning("Redis xreadgroup error: %s", exc)
                await asyncio.sleep(1.0)
                continue

            if not entries:
                continue

            for _stream_name, messages in entries:
                for msg_id, fields in messages:
                    payload = fields.get("payload")
                    if not payload:
                        await client.xack(self._command_stream_key, self._group, msg_id)
                        continue
                    try:
                        cmd = EngineCommand.model_validate_json(payload)
                    except (ValidationError, ValueError) as exc:
                        logger.error("Invalid EngineCommand %s: %s", msg_id, exc)
                        await client.xack(self._command_stream_key, self._group, msg_id)
                        continue

                    yield cmd
                    try:
                        await client.xack(self._command_stream_key, self._group, msg_id)
                    except (aioredis.RedisError, OSError, RuntimeError) as exc:
                        if not self._closed:
                            logger.warning("Failed to ACK command %s: %s", msg_id, exc)

    async def publish_event(self, event: AgentEvent) -> None:
        client = self._ensure_client()
        encoded = event.model_dump_json()
        history_key = self._event_history_key(event.thread_id)
        pipe = client.pipeline()
        pipe.rpush(history_key, encoded)
        pipe.ltrim(history_key, -self._history_size, -1)
        pipe.expire(history_key, 86400)
        pipe.publish(self._event_channel(event.thread_id), encoded)
        await pipe.execute()

    async def subscribe_events(
        self, thread_id: str, *, replay_history: bool = False
    ) -> AsyncIterator[AgentEvent]:
        client = self._ensure_client()
        channel = self._event_channel(thread_id)
        pubsub = client.pubsub()
        seen_ids: set[str] = set()

        # Subscribe FIRST before fetching history to avoid missing events published in between.
        await pubsub.subscribe(channel)
        try:
            if replay_history:
                for item in await self.get_recent_events(thread_id):
                    seen_ids.add(item.id)
                    yield item

            while not self._closed:
                try:
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=1.0
                    )
                except asyncio.CancelledError:
                    break
                except (aioredis.RedisError, OSError, RuntimeError) as exc:
                    if self._closed:
                        break
                    logger.warning("Redis pubsub read error: %s", exc)
                    await asyncio.sleep(0.2)
                    continue

                if message is None:
                    await asyncio.sleep(0.02)
                    continue
                data = message.get("data")
                if not isinstance(data, str):
                    continue
                try:
                    event = AgentEvent.model_validate_json(data)
                except (ValidationError, ValueError) as exc:
                    logger.warning("Skipping malformed AgentEvent on %s: %s", channel, exc)
                    continue
                if event.id in seen_ids:
                    continue
                seen_ids.add(event.id)
                yield event
        finally:
            with contextlib.suppress(aioredis.RedisError, OSError, RuntimeError):
                await pubsub.unsubscribe(channel)
            with contextlib.suppress(aioredis.RedisError, OSError, RuntimeError):
                await pubsub.aclose()

    async def get_recent_events(self, thread_id: str, limit: int = 200) -> list[AgentEvent]:
        client = self._ensure_client()
        limit = max(1, int(limit))
        raw_items = await client.lrange(self._event_history_key(thread_id), -limit, -1)
        events: list[AgentEvent] = []
        for item in raw_items:
            try:
                events.append(AgentEvent.model_validate_json(item))
            except (ValidationError, ValueError) as exc:
                logger.warning("Skipping malformed historical event: %s", exc)
        return events
