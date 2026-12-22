"""Lazily created queue clients shared by the API process."""

from typing import TYPE_CHECKING

import redis.asyncio as aioredis

from app.config import Settings, get_settings

if TYPE_CHECKING:
    from app.queue.kafka_broker import KafkaPublisher

_client: aioredis.Redis | None = None
_publisher: "KafkaPublisher | None" = None


def queue_configured(settings: Settings) -> bool:
    """Redis holds the job records with either backend, so it is always needed."""
    if not settings.redis_url:
        return False
    return settings.story_queue_backend == "redis" or bool(settings.kafka_bootstrap_servers)


def get_redis() -> aioredis.Redis | None:
    """Return the shared client, or None when the queue is not configured.

    Created on first use so an API without Redis never opens a connection.
    """
    global _client
    settings = get_settings()
    if not queue_configured(settings):
        return None
    if _client is None:
        _client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _client


def get_publisher() -> "KafkaPublisher | None":
    """Where new jobs are published, or None for the Redis stream."""
    global _publisher
    settings = get_settings()
    if settings.story_queue_backend != "kafka":
        return None
    if _publisher is None:
        # Imported here: aiokafka is an optional extra the Redis setup never needs.
        from app.queue.kafka_broker import KafkaPublisher

        _publisher = KafkaPublisher(settings)
    return _publisher


async def close_queue() -> None:
    global _client, _publisher
    if _publisher is not None:
        await _publisher.close()
        _publisher = None
    if _client is not None:
        await _client.aclose()
        _client = None
