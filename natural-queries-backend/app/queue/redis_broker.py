"""The queue on Redis Streams.

A message stays in the group's pending list (PEL) until it is acked, so a worker that
dies mid-job leaves it there and another worker claims it after the visibility timeout.
Retries wait in a ZSET scored by their due time.
"""

import time

import redis.asyncio as aioredis
from redis.exceptions import ResponseError

from app.config import Settings
from app.queue import keys
from app.queue import worker_metrics as m
from app.queue.broker import Message, Stats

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


async def claim_stalled(r: aioredis.Redis, consumer: str, settings: Settings, count: int = 10):
    """Take over messages whose consumer stopped (crash recovery)."""
    idle_ms = settings.story_job_visibility_timeout_seconds * 1000
    result = await r.xautoclaim(keys.STREAM, keys.GROUP, consumer, idle_ms, "0-0", count=count)
    claimed = result[1]
    if claimed:
        m.CLAIMED.inc(len(claimed))
    return claimed


async def idle_block_ms(r: aioredis.Redis, settings: Settings, now: float | None = None) -> int:
    """How long the embedded loop may block: the idle setting, or less if a retry is due sooner."""
    idle = max(settings.story_worker_idle_block_seconds, 1) * 1000
    soonest = await r.zrange(keys.DELAYED, 0, 0, withscores=True)
    if not soonest:
        return idle
    due_in = (soonest[0][1] - (time.time() if now is None else now)) * 1000
    return int(min(idle, max(due_in, 50)))


class RedisBroker:
    """The functions above behind the ``Broker`` interface. Does not own the client."""

    def __init__(self, r: aioredis.Redis, consumer: str, settings: Settings) -> None:
        self._r = r
        self._consumer = consumer
        self._settings = settings

    async def setup(self) -> None:
        await ensure_group(self._r)

    async def recover(self) -> list[Message]:
        await move_due(self._r)
        claimed = await claim_stalled(self._r, self._consumer, self._settings)
        return [Message(msg_id, fields or {}) for msg_id, fields in claimed]

    async def receive(self, block_ms: int) -> list[Message]:
        resp = await self._r.xreadgroup(
            keys.GROUP, self._consumer, {keys.STREAM: ">"}, count=1, block=block_ms or None
        )
        return [
            Message(msg_id, fields or {})
            for _stream, messages in resp or []
            for msg_id, fields in messages
        ]

    async def ack(self, msg_id: str) -> None:
        await self._r.xack(keys.STREAM, keys.GROUP, msg_id)

    async def touch(self, msg_id: str) -> None:
        # Claiming our own message resets its idle time.
        await self._r.xclaim(keys.STREAM, keys.GROUP, self._consumer, 0, [msg_id], justid=True)

    async def retry(self, job_id: str, fields: dict[str, str], attempt: int, delay: float) -> None:
        await self._r.zadd(keys.DELAYED, {job_id: time.time() + delay})

    async def dead_letter(self, entry: dict[str, str]) -> None:
        await self._r.xadd(keys.DLQ, entry)

    async def idle_block_ms(self) -> int:
        return await idle_block_ms(self._r, self._settings)

    async def stats(self) -> Stats:
        depth = 0
        for group in await self._r.xinfo_groups(keys.STREAM):
            if group["name"] == keys.GROUP:
                # lag is None when Redis cannot compute it (after deletions); count as 0.
                depth = (group.get("lag") or 0) + group["pending"]
        return Stats(depth, await self._r.zcard(keys.DELAYED), await self._r.xlen(keys.DLQ))

    async def close(self) -> None:
        return None
