"""API side of the queue: enqueue a job and read its record."""

import hashlib
import json
import time
import uuid
from typing import TYPE_CHECKING, Any

from opentelemetry import propagate
from redis.asyncio import Redis

from app.queue import keys
from app.queue.broker import QueueUnavailable
from app.queue.metrics import JOBS_ENQUEUED
from app.story import cache as story_cache

if TYPE_CHECKING:
    from app.queue.kafka_broker import KafkaPublisher


def idempotency_digest(request: dict[str, Any], header: str | None) -> str:
    """Bounded key for dedupe: the caller's header, else the story cache key.

    The cache key already ignores element/skill order, so the same lesson asked
    for twice maps to one job instead of two paid generations.
    """
    if header:
        raw = "h:" + header
    else:
        raw = "d:" + story_cache.make_key(
            request["mode"],
            request["elements"],
            request["skills"],
            request["difficulty"],
            request.get("model"),
        )
    return hashlib.sha256(raw.encode()).hexdigest()


async def enqueue(
    r: Redis,
    request: dict[str, Any],
    idem_header: str | None,
    ttl: int,
    publisher: "KafkaPublisher | None" = None,
) -> tuple[str, bool]:
    """Queue a job. Returns (job_id, created); created is False for a duplicate.

    The record always goes to Redis. The message goes to ``publisher``, or to the
    Redis stream when there is none.
    """
    digest = idempotency_digest(request, idem_header)
    idem = keys.idem_key(digest)
    job_id = uuid.uuid4().hex

    # NX makes concurrent duplicates race safely: exactly one caller wins.
    if not await r.set(idem, job_id, nx=True, ex=ttl):
        existing = await r.get(idem)
        status = await r.hget(keys.job_key(existing), "status") if existing else None
        if status and status != "dead":
            return existing, False
        # The winner died before writing its record, or the earlier job was
        # dead-lettered: asking again should mean trying again, so take the key over.
        await r.set(idem, job_id, ex=ttl)

    carrier: dict[str, str] = {}
    propagate.inject(carrier)  # empty when tracing is off
    traceparent = carrier.get("traceparent", "")
    tracestate = carrier.get("tracestate", "")

    jk = keys.job_key(job_id)
    async with r.pipeline(transaction=True) as pipe:
        pipe.hset(
            jk,
            mapping={
                "status": "queued",
                "request": json.dumps(request),
                "attempts": 0,
                "created_at": time.time(),
                "started_at": "",
                "finished_at": "",
                "result": "",
                "error": "",
                "traceparent": traceparent,
                "tracestate": tracestate,
            },
        )
        pipe.expire(jk, ttl)
        await pipe.execute()

    message = {"job_id": job_id, "traceparent": traceparent, "tracestate": tracestate}
    if publisher is None:
        await r.xadd(keys.STREAM, message, maxlen=keys.STREAM_MAXLEN, approximate=True)
    else:
        try:
            await publisher.publish(message)
        except QueueUnavailable:
            # The record and the message are in two systems now, so one can succeed
            # alone. Left "queued", the record would answer every repeat of this
            # request with a job nobody will run. Dead means the next one starts over,
            # and if the message did get through, the worker skips a dead job.
            await r.hset(
                jk,
                mapping={
                    "status": "dead",
                    "error": "the job could not be queued",
                    "finished_at": time.time(),
                },
            )
            raise
    JOBS_ENQUEUED.inc()
    return job_id, True


async def get_job(r: Redis, job_id: str) -> dict[str, str] | None:
    data = await r.hgetall(keys.job_key(job_id))
    return data or None
