"""Story job worker: ``python -m app.queue.worker``.

Delivery is at-least-once. A message stays in the group's pending list (PEL)
until it is acked, so a worker that dies mid-job leaves it there and another
worker claims it after the visibility timeout. Failures are retried with
backoff through a delayed ZSET, and exhausted or malformed jobs go to a
dead-letter stream. The job hash, not the message, is the source of truth.
"""

import asyncio
import contextlib
import json
import logging
import os
import random
import signal
import socket
import time
from typing import Literal

import redis.asyncio as aioredis
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind
from prometheus_client import start_http_server
from pydantic import BaseModel, ValidationError
from redis.exceptions import RedisError, ResponseError

from app.config import Settings, get_settings
from app.queue import keys
from app.queue import worker_metrics as m
from app.story import generate_story
from app.story.models import Difficulty
from app.tracing import setup_worker_tracing, shutdown_tracing

log = logging.getLogger("natural_queries.worker")
tracer = trace.get_tracer("natural_queries.worker")

BACKOFF_CAP_SECONDS = 60.0
DONE_STATUSES = {"succeeded", "dead"}


class JobRequest(BaseModel):
    """The stored request. No API key: those never enter the queue."""

    mode: Literal["single", "multi"]
    elements: list[str]
    skills: list[str]
    difficulty: Difficulty
    model: str | None = None


# Atomically move due ids from the delayed ZSET onto the stream. Redis runs the
# script as one step, so only one worker moves each id and a crash cannot lose it
# between the remove and the add.
_MOVE_DUE = """
local ids = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', ARGV[1], 'LIMIT', 0, ARGV[2])
for _, id in ipairs(ids) do
  redis.call('ZREM', KEYS[1], id)
  local tp = redis.call('HGET', ARGV[3] .. id, 'traceparent') or ''
  local ts = redis.call('HGET', ARGV[3] .. id, 'tracestate') or ''
  redis.call('XADD', KEYS[2], 'MAXLEN', '~', ARGV[4], '*',
             'job_id', id, 'traceparent', tp, 'tracestate', ts)
end
return #ids
"""

# Release the lock only if we still own it.
_UNLOCK = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end
return 0
"""


def consumer_name() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def backoff_delay(attempt: int, base: float) -> float:
    """Seconds to wait before retry number ``attempt`` (1-based)."""
    delay = min(BACKOFF_CAP_SECONDS, base * 2 ** (attempt - 1))
    return min(BACKOFF_CAP_SECONDS, delay + random.uniform(0, min(1.0, delay * 0.1)))


async def ensure_group(r: aioredis.Redis) -> None:
    try:
        await r.xgroup_create(keys.STREAM, keys.GROUP, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def move_due(r: aioredis.Redis, now: float | None = None) -> int:
    moved = await r.eval(
        _MOVE_DUE,
        2,
        keys.DELAYED,
        keys.STREAM,
        str(time.time() if now is None else now),
        "100",
        keys.JOB_PREFIX,
        str(keys.STREAM_MAXLEN),
    )
    return int(moved)


async def _dead_letter(
    r: aioredis.Redis,
    msg_id: str,
    fields: dict[str, str],
    reason: str,
    error: str,
    job_id: str | None = None,
) -> None:
    entry = {**{k: v for k, v in fields.items() if v is not None}, "reason": reason, "error": error}
    await r.xadd(keys.DLQ, entry)
    if job_id:
        await r.hset(
            keys.job_key(job_id),
            mapping={"status": "dead", "error": error, "finished_at": time.time()},
        )
    await r.xack(keys.STREAM, keys.GROUP, msg_id)
    m.DEAD_LETTERED.labels(reason).inc()
    m.JOBS.labels("dead").inc()
    log.warning("job dead-lettered", extra={"job_id": job_id, "reason": reason})


async def _heartbeat(
    r: aioredis.Redis, consumer: str, msg_id: str, job_id: str, settings: Settings
) -> None:
    """Keep a long job from looking dead: extend the lock and reset the message's idle time.

    A killed worker stops beating, so recovery still happens after the timeout.
    """
    timeout = settings.story_job_visibility_timeout_seconds
    while True:
        await asyncio.sleep(max(timeout / 3, 0.05))
        try:
            if await r.get(keys.lock_key(job_id)) == consumer:
                await r.pexpire(keys.lock_key(job_id), max(timeout * 1000, 1))
            await r.xclaim(keys.STREAM, keys.GROUP, consumer, 0, [msg_id], justid=True)
        except RedisError:
            log.exception("heartbeat failed")


async def process_message(
    r: aioredis.Redis,
    consumer: str,
    msg_id: str,
    fields: dict[str, str] | None,
    settings: Settings,
) -> str:
    """Handle one delivered message. Returns what happened (used by tests and logs)."""
    fields = fields or {}
    job_id = fields.get("job_id")
    job = await r.hgetall(keys.job_key(job_id)) if job_id else {}

    # A message that can never succeed: dead-letter now rather than retry forever.
    if not job:
        await _dead_letter(r, msg_id, fields, "malformed", "missing or unknown job id")
        return "malformed"
    try:
        request = JobRequest.model_validate(json.loads(job.get("request", "")))
    except (ValueError, ValidationError) as exc:
        await _dead_letter(r, msg_id, fields, "malformed", f"bad request: {exc}"[:500], job_id)
        return "malformed"

    # Duplicate delivery of a finished job (retry race, redelivery after a late ack).
    if job.get("status") in DONE_STATUSES:
        await r.xack(keys.STREAM, keys.GROUP, msg_id)
        return "duplicate"

    # One runner per job. Not acked: if the holder is alive it finishes, and if it
    # is dead the lock expires and this message is claimed again.
    lock = keys.lock_key(job_id)
    if not await r.set(
        lock, consumer, nx=True, px=max(settings.story_job_visibility_timeout_seconds * 1000, 1)
    ):
        return "locked"

    attempts = int(job.get("attempts") or 0)
    max_attempts = settings.story_job_max_attempts
    if job.get("status") == "running":
        # Still "running" from an earlier delivery: that worker died mid-job. Count
        # the crash as an attempt so a job that keeps killing workers stops.
        attempts += 1
        await r.hset(keys.job_key(job_id), "attempts", attempts)
        if attempts >= max_attempts:
            await _dead_letter(
                r, msg_id, fields, "max_attempts", "worker died repeatedly on this job", job_id
            )
            await r.eval(_UNLOCK, 1, lock, consumer)
            return "dead"

    await r.hset(
        keys.job_key(job_id), mapping={"status": "running", "started_at": time.time(), "error": ""}
    )
    carrier = {k: fields[k] for k in ("traceparent", "tracestate") if fields.get(k)}
    beat = asyncio.create_task(_heartbeat(r, consumer, msg_id, job_id, settings))
    started = time.perf_counter()
    try:
        with tracer.start_as_current_span(
            "story.job.process",
            context=propagate.extract(carrier),
            kind=SpanKind.CONSUMER,
            attributes={"job.id": job_id, "job.attempt": attempts + 1},
        ):
            story = await generate_story(
                request.mode,
                request.elements,
                request.skills,
                request.difficulty,
                model=request.model,
                use_cache=settings.cache_enabled,
            )
    except Exception as exc:  # any failure is retried; CancelledError is not caught on purpose
        m.JOB_DURATION.observe(time.perf_counter() - started)
        return await _fail(r, consumer, msg_id, fields, job_id, attempts + 1, exc, settings)
    finally:
        beat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await beat

    m.JOB_DURATION.observe(time.perf_counter() - started)
    finished = time.time()
    await r.hset(
        keys.job_key(job_id),
        mapping={
            "status": "succeeded",
            "result": story.model_dump_json(),
            "finished_at": finished,
            "error": "",
        },
    )
    await r.xack(keys.STREAM, keys.GROUP, msg_id)
    await r.eval(_UNLOCK, 1, lock, consumer)
    m.JOBS.labels("succeeded").inc()
    with contextlib.suppress(KeyError, ValueError):
        m.JOB_LATENCY.observe(finished - float(job["created_at"]))
    return "succeeded"


async def _fail(
    r: aioredis.Redis,
    consumer: str,
    msg_id: str,
    fields: dict[str, str],
    job_id: str,
    attempts: int,
    exc: Exception,
    settings: Settings,
) -> str:
    error = f"{type(exc).__name__}: {exc}"[:500]
    lock = keys.lock_key(job_id)
    if attempts >= settings.story_job_max_attempts:
        await r.hset(keys.job_key(job_id), "attempts", attempts)
        await _dead_letter(r, msg_id, fields, "max_attempts", error, job_id)
        await r.eval(_UNLOCK, 1, lock, consumer)
        return "dead"

    delay = backoff_delay(attempts, settings.story_job_backoff_base_seconds)
    await r.hset(
        keys.job_key(job_id), mapping={"status": "retrying", "attempts": attempts, "error": error}
    )
    # Schedule before acking: a crash in between duplicates the job (harmless) and
    # never loses it.
    await r.zadd(keys.DELAYED, {job_id: time.time() + delay})
    await r.xack(keys.STREAM, keys.GROUP, msg_id)
    await r.eval(_UNLOCK, 1, lock, consumer)
    m.RETRIES.inc()
    m.JOBS.labels("retried").inc()
    log.info("job will retry", extra={"job_id": job_id, "attempt": attempts, "delay": delay})
    return "retried"


async def claim_stalled(r: aioredis.Redis, consumer: str, settings: Settings, count: int = 10):
    """Take over messages whose consumer stopped (crash recovery)."""
    idle_ms = settings.story_job_visibility_timeout_seconds * 1000
    result = await r.xautoclaim(keys.STREAM, keys.GROUP, consumer, idle_ms, "0-0", count=count)
    claimed = result[1]
    if claimed:
        m.CLAIMED.inc(len(claimed))
    return claimed


async def refresh_gauges(r: aioredis.Redis) -> None:
    for group in await r.xinfo_groups(keys.STREAM):
        if group["name"] == keys.GROUP:
            # lag is None when Redis cannot compute it (after deletions); count as 0.
            m.QUEUE_DEPTH.set((group.get("lag") or 0) + group["pending"])
    m.QUEUE_DELAYED.set(await r.zcard(keys.DELAYED))
    m.DLQ_SIZE.set(await r.xlen(keys.DLQ))


async def run_once(
    r: aioredis.Redis,
    consumer: str,
    settings: Settings,
    block_ms: int = 1000,
    gauges: bool = True,
) -> int:
    """One loop iteration: move due retries, recover stalled work, read new work.

    ``gauges=False`` refreshes the queue gauges only after work was handled, which
    keeps an idle loop to a few Redis commands.
    """
    await move_due(r)
    handled = 0
    for msg_id, fields in await claim_stalled(r, consumer, settings):
        await process_message(r, consumer, msg_id, fields, settings)
        handled += 1
    resp = await r.xreadgroup(
        keys.GROUP, consumer, {keys.STREAM: ">"}, count=1, block=block_ms or None
    )
    for _stream, messages in resp or []:
        for msg_id, fields in messages:
            await process_message(r, consumer, msg_id, fields, settings)
            handled += 1
    if gauges or handled:
        try:
            await refresh_gauges(r)
        except RedisError:
            log.exception("could not refresh queue gauges")
    return handled


async def idle_block_ms(r: aioredis.Redis, settings: Settings, now: float | None = None) -> int:
    """How long the embedded loop may block: the idle setting, or less if a retry is due sooner."""
    idle = max(settings.story_worker_idle_block_seconds, 1) * 1000
    soonest = await r.zrange(keys.DELAYED, 0, 0, withscores=True)
    if not soonest:
        return idle
    due_in = (soonest[0][1] - (time.time() if now is None else now)) * 1000
    return int(min(idle, max(due_in, 50)))


async def run_embedded(settings: Settings | None = None, r: aioredis.Redis | None = None) -> None:
    """The worker loop as a task inside the API process. Runs until cancelled.

    Same delivery guarantees as the separate worker: a job cut off by a shutdown
    stays unacked in the pending list and is claimed after the visibility timeout,
    by this process on its next start or by any other worker. The loop blocks on
    the stream for a long time when idle, because every wake-up costs commands.
    """
    settings = settings or get_settings()
    own = r is None
    if r is None:
        # Its own client: a blocking read must not hold the API's connection.
        r = aioredis.from_url(settings.redis_url, decode_responses=True)
    consumer = consumer_name()
    backoff = 2.0
    ready = False
    log.info("embedded worker started", extra={"consumer": consumer})
    try:
        while True:
            try:
                if not ready:
                    await ensure_group(r)
                    ready = True
                block = await idle_block_ms(r, settings)
                await run_once(r, consumer, settings, block_ms=block, gauges=False)
                backoff = 2.0
            except RedisError:
                # Redis unreachable: wait longer each time, up to a minute.
                log.exception("redis error in embedded worker loop")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
    finally:
        if own:
            with contextlib.suppress(Exception):
                await r.aclose()
        log.info("embedded worker stopped")


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(message)s")
    if not settings.redis_url:
        raise SystemExit("REDIS_URL is not set; the worker has nothing to consume")

    setup_worker_tracing()
    port = int(os.environ.get("WORKER_METRICS_PORT", "9100"))
    start_http_server(port)  # /metrics doubles as the liveness probe

    r = aioredis.from_url(settings.redis_url, decode_responses=True)
    consumer = consumer_name()
    await ensure_group(r)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    log.info("worker started", extra={"consumer": consumer, "metrics_port": port})
    try:
        while not stop.is_set():
            try:
                await run_once(r, consumer, settings)
            except RedisError:
                # Redis restarting or briefly unreachable: back off and keep going.
                log.exception("redis error in worker loop")
                await asyncio.sleep(2)
    finally:
        # An unfinished message is left unacked on purpose; the PEL recovers it.
        await r.aclose()
        shutdown_tracing()
        log.info("worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
