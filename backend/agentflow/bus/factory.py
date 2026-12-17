"""EventBus factory with automatic Redis-to-InMemory fallback for local dev."""

from __future__ import annotations

import logging
from urllib.parse import urlsplit, urlunsplit

from agentflow.bus.base import EventBus
from agentflow.bus.memory_bus import InMemoryEventBus
from agentflow.bus.redis_bus import RedisEventBus
from agentflow.config.settings import AgentFlowSettings

logger = logging.getLogger(__name__)


def _redact_url(url: str) -> str:
    """Strip credentials from a URL before logging or raising errors."""
    try:
        parts = urlsplit(url)
        if parts.password or parts.username:
            host = parts.hostname or ""
            port = f":{parts.port}" if parts.port else ""
            netloc = f"***@{host}{port}"
            return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except ValueError:
        return url
    return url


async def create_event_bus(
    settings: AgentFlowSettings, *, consumer_name: str | None = None
) -> EventBus:
    """Create and connect either RedisEventBus (when enabled/distributed) or InMemoryEventBus."""
    use_redis = settings.redis.enabled or settings.mode == "distributed"
    if use_redis:
        safe_url = _redact_url(settings.redis.url)
        bus = RedisEventBus(
            settings.redis.url,
            stream_prefix=settings.redis.stream_prefix,
            consumer_name=consumer_name,
        )
        try:
            await bus.connect()
            logger.info("Connected to RedisEventBus at %s", safe_url)
            return bus
        except Exception as exc:
            await bus.close()
            if settings.mode == "distributed":
                raise RuntimeError(
                    f"Distributed mode requires Redis at {safe_url}: {exc}"
                ) from exc
            logger.warning(
                "Redis unavailable at %s (%s); falling back to InMemoryEventBus for embedded mode.",
                safe_url,
                exc,
            )

    mem_bus = InMemoryEventBus()
    await mem_bus.connect()
    return mem_bus
