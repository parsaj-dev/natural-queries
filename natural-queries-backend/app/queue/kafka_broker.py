"""The queue on a Kafka-compatible broker (STORY_QUEUE_BACKEND=kafka).

Kafka is a log, not a queue, so three things Redis Streams gives per message are built
here from what Kafka does have:

- **Ack.** Kafka stores one committed offset per partition, not a flag per message.
  Committing offset 8 says 7 and everything before it is done. So a worker holds one
  message at a time and a partition never moves past a message that is not finished:
  an unacked one is rewound and delivered again before anything behind it.
- **Crash recovery.** There is no pending list to claim from. A dead worker stops
  heartbeating, the group gives its partitions to another worker after the session
  timeout, and that one starts at the last committed offset.
- **Delayed retry.** Kafka cannot hold a message back. A retry goes to a retry topic
  with a not-before time, and the worker pauses that partition until then. There is one
  topic per backoff step, because a partition is read in order and a 60 s wait must not
  sit in front of a 2 s one.

Only imported when the backend is selected; aiokafka is an optional extra.
"""

import asyncio
import contextlib
import json
import logging
import time
from dataclasses import dataclass

from aiokafka import (
    AIOKafkaConsumer,
    AIOKafkaProducer,
    ConsumerRebalanceListener,
    ConsumerRecord,
    TopicPartition,
)
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.errors import CommitFailedError, IllegalStateError, KafkaError

from app.config import Settings
from app.queue.broker import Message, QueueUnavailable, Stats

log = logging.getLogger("natural_queries.kafka")

# Steps 1 to 3 have a topic each; every later one shares the fourth. The default of 4
# attempts makes 3 retries, so by default no two backoffs share a topic.
RETRY_STEPS = 4
NOT_BEFORE = "not-before-ms"
# A retry is never held longer than this, whatever its header says.
MAX_HOLD_SECONDS = 90.0
# Pause before an unacked message is tried again by the same worker.
REDELIVER_SECONDS = 1.0
# Give up on a broker call after this long rather than hang a request or the loop.
CALL_TIMEOUT_SECONDS = 15.0
TOPIC_ALREADY_EXISTS = 36


@dataclass(frozen=True)
class Topics:
    prefix: str

    @property
    def jobs(self) -> str:
        return f"{self.prefix}.jobs"

    @property
    def dlq(self) -> str:
        return f"{self.prefix}.dlq"

    @property
    def group(self) -> str:
        return f"{self.prefix}.workers"

    @property
    def retries(self) -> list[str]:
        return [self.retry(step) for step in range(1, RETRY_STEPS + 1)]

    def retry(self, attempt: int) -> str:
        return f"{self.prefix}.retry.{min(max(attempt, 1), RETRY_STEPS)}"


@contextlib.asynccontextmanager
async def _broker_call(what: str):
    """Bound a call and turn every client error into the one the worker and API handle."""
    try:
        async with asyncio.timeout(CALL_TIMEOUT_SECONDS):
            yield
    except (KafkaError, TimeoutError, OSError) as exc:
        raise QueueUnavailable(f"kafka {what} failed: {type(exc).__name__}: {exc}") from exc


def _decode(value: bytes | None) -> dict[str, str]:
    """The message fields. Bytes that are not ours have no job id, so the worker
    dead-letters them as malformed; the start of them is kept for whoever looks."""
    try:
        data = json.loads(value or b"")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return {"raw": (value or b"")[:500].decode(errors="replace")}
    return {str(k): v if isinstance(v, str) else json.dumps(v) for k, v in data.items()}


def _not_before(record: ConsumerRecord) -> float:
    """Epoch second this message is due. 0 for one that was never delayed."""
    for name, value in record.headers:
        if name == NOT_BEFORE:
            with contextlib.suppress(ValueError):
                return min(int(value) / 1000, record.timestamp / 1000 + MAX_HOLD_SECONDS)
    return 0.0


async def ensure_topics(settings: Settings) -> None:
    topics = Topics(settings.kafka_topic_prefix)
    n, copies = settings.kafka_partitions, settings.kafka_replication_factor
    wanted = [NewTopic(name, n, copies) for name in [topics.jobs, *topics.retries]]
    # Dead letters wait for a person, so the usual time-based deletion is off.
    wanted.append(NewTopic(topics.dlq, 1, copies, topic_configs={"retention.ms": "-1"}))
    admin = AIOKafkaAdminClient(bootstrap_servers=settings.kafka_bootstrap_servers)
    try:
        await admin.start()
        response = await admin.create_topics(wanted)
        for name, code, *detail in response.topic_errors:
            if code not in (0, TOPIC_ALREADY_EXISTS):
                raise QueueUnavailable(f"could not create topic {name}: {code} {detail}")
    finally:
        await admin.close()


class KafkaPublisher:
    """Producer side, shared by the API (new jobs) and the worker (retries, dead letters)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._topics = Topics(settings.kafka_topic_prefix)
        self._producer: AIOKafkaProducer | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> AIOKafkaProducer:
        async with self._lock:
            if self._producer is None:
                async with _broker_call("connect"):
                    await ensure_topics(self._settings)
                    producer = AIOKafkaProducer(
                        bootstrap_servers=self._settings.kafka_bootstrap_servers,
                        # Confirmed by every in-sync replica, and the producer's own
                        # network retries cannot write the same message twice.
                        acks="all",
                        enable_idempotence=True,
                    )
                    try:
                        await producer.start()
                    except BaseException:
                        await producer.stop()
                        raise
                self._producer = producer
            return self._producer

    async def send(
        self, topic: str, fields: dict[str, str], headers: list[tuple[str, bytes]] | None = None
    ) -> None:
        """Returns once the broker has stored the message."""
        producer = await self.start()
        # Keyed by job, so all messages of one job in a topic share a partition.
        key = fields["job_id"].encode() if fields.get("job_id") else None
        async with _broker_call("send"):
            await producer.send_and_wait(
                topic, json.dumps(fields).encode(), key=key, headers=headers
            )

    async def publish(self, fields: dict[str, str]) -> None:
        await self.send(self._topics.jobs, fields)

    async def partitions(self, topic: str) -> list[TopicPartition]:
        producer = await self.start()
        return [TopicPartition(topic, p) for p in await producer.partitions_for(topic)]

    async def close(self) -> None:
        producer, self._producer = self._producer, None
        if producer is not None:
            await producer.stop()


class KafkaBroker(ConsumerRebalanceListener):
    def __init__(self, consumer_name: str, settings: Settings) -> None:
        self._name = consumer_name
        self._settings = settings
        self._topics = Topics(settings.kafka_topic_prefix)
        self._publisher = KafkaPublisher(settings)
        self._consumer: AIOKafkaConsumer | None = None
        # The message handed to the worker and not acked yet. At most one.
        self._unacked: tuple[TopicPartition, int] | None = None
        # Partitions paused until a time: a retry not yet due, or a redelivery.
        self._held: dict[TopicPartition, float] = {}
        self._turn = 0

    async def setup(self) -> None:
        await self._publisher.start()
        if self._consumer is not None:
            return
        visibility_ms = self._settings.story_job_visibility_timeout_seconds * 1000
        # Brokers refuse a session timeout under 6 s or (Redpanda) over 5 minutes.
        session_ms = min(max(visibility_ms, 6_000), 300_000)
        consumer = AIOKafkaConsumer(
            bootstrap_servers=self._settings.kafka_bootstrap_servers,
            client_id=self._name,
            group_id=self._topics.group,
            # Only an explicit ack commits. The default commits on a timer, which
            # would mark a job done while it is still running.
            enable_auto_commit=False,
            # A new group starts at the oldest job, not at whatever arrives next.
            auto_offset_reset="earliest",
            session_timeout_ms=session_ms,
            heartbeat_interval_ms=min(session_ms // 3, 3_000),
            # touch() polls every third of the visibility timeout during a job.
            max_poll_interval_ms=2 * max(session_ms, visibility_ms),
        )
        consumer.subscribe([self._topics.jobs, *self._topics.retries], listener=self)
        async with _broker_call("join"):
            try:
                await consumer.start()
            except BaseException:
                await consumer.stop()
                raise
        self._consumer = consumer

    # Rebalance callbacks. After one, every partition restarts from its committed
    # offset, so a message in hand is delivered again to whoever owns it now and the
    # job's lock and status decide whether it runs.

    def on_partitions_revoked(self, revoked) -> None:
        self._unacked = None
        self._held.clear()

    def on_partitions_assigned(self, assigned) -> None:
        log.info("partitions assigned", extra={"consumer": self._name, "count": len(assigned)})

    async def recover(self) -> list[Message]:
        # Nothing to do: the group moves a dead worker's partitions by itself, and
        # receive() reads the retry topics.
        return []

    async def receive(self, block_ms: int) -> list[Message]:
        if self._unacked is not None:
            tp, offset = self._unacked
            self._unacked = None
            self._hold(tp, offset, time.time() + REDELIVER_SECONDS)

        deadline = time.monotonic() + block_ms / 1000
        try:
            while True:
                self._apply_holds()
                left = max(deadline - time.monotonic(), 0)
                record = await self._next_record(left)
                if record is None:
                    if time.monotonic() >= deadline:
                        return []
                    continue
                tp = TopicPartition(record.topic, record.partition)
                due = _not_before(record)
                if due > time.time():
                    self._hold(tp, record.offset, due)
                    continue
                self._unacked = (tp, record.offset)
                msg_id = f"{record.topic}:{record.partition}:{record.offset}"
                return [Message(msg_id, _decode(record.value))]
        except (KafkaError, OSError) as exc:
            raise QueueUnavailable(f"kafka receive failed: {exc}") from exc

    async def _next_record(self, wait_seconds: float) -> ConsumerRecord | None:
        # Take turns between partitions. A plain poll drains one partition's fetched
        # batch first, which could keep a due retry waiting behind a long backlog.
        partitions = sorted(self._consumer.assignment())
        for i in range(len(partitions)):
            tp = partitions[(self._turn + i) % len(partitions)]
            got = await self._consumer.getmany(tp, timeout_ms=0, max_records=1)
            if got:
                self._turn = (self._turn + i + 1) % len(partitions)
                return next(iter(got.values()))[0]
        if self._held:
            wait_seconds = min(wait_seconds, max(min(self._held.values()) - time.time(), 0.01))
        got = await self._consumer.getmany(timeout_ms=int(wait_seconds * 1000), max_records=1)
        return next(iter(got.values()))[0] if got else None

    def _hold(self, tp: TopicPartition, offset: int, until: float) -> None:
        """Put a message back and leave its partition alone until ``until``."""
        if tp in self._consumer.assignment():
            self._consumer.seek(tp, offset)
            self._held[tp] = until

    def _apply_holds(self) -> None:
        now = time.time()
        self._held = {tp: until for tp, until in self._held.items() if until > now}
        for tp in self._consumer.assignment():
            if tp in self._held:
                self._consumer.pause(tp)
            else:
                self._consumer.resume(tp)

    async def ack(self, msg_id: str) -> None:
        topic, partition, offset = msg_id.rsplit(":", 2)
        tp = TopicPartition(topic, int(partition))
        try:
            async with _broker_call("commit"):
                await self._consumer.commit({tp: int(offset) + 1})
        except QueueUnavailable as exc:
            if not isinstance(exc.__cause__, (CommitFailedError, IllegalStateError)):
                raise
            # The partition went to another worker mid-job. It gets the message again,
            # sees the finished job record and acks it without running the job twice.
            log.info("partition moved before the ack", extra={"msg_id": msg_id})
        self._unacked = None

    async def touch(self, msg_id: str) -> None:
        # The client heartbeats by itself, but the group also drops a member that stops
        # polling. Poll with everything paused, and put back anything that slips through.
        async with _broker_call("poll"):
            self._consumer.pause(*self._consumer.assignment())
            got = await self._consumer.getmany(timeout_ms=0, max_records=1)
            for tp, records in got.items():
                self._consumer.seek(tp, records[0].offset)

    async def retry(self, job_id: str, fields: dict[str, str], attempt: int, delay: float) -> None:
        due_ms = int((time.time() + delay) * 1000)
        await self._publisher.send(
            self._topics.retry(attempt), fields, [(NOT_BEFORE, str(due_ms).encode())]
        )

    async def dead_letter(self, entry: dict[str, str]) -> None:
        await self._publisher.send(self._topics.dlq, entry)

    async def idle_block_ms(self) -> int:
        # receive() already wakes for the next due retry.
        return max(self._settings.story_worker_idle_block_seconds, 1) * 1000

    async def stats(self) -> Stats:
        async with _broker_call("stats"):
            depth = await self._lag([self._topics.jobs])
            delayed = await self._lag(self._topics.retries)
            dlq = await self._publisher.partitions(self._topics.dlq)
            end = await self._consumer.end_offsets(dlq)
            begin = await self._consumer.beginning_offsets(dlq)
        return Stats(depth, delayed, sum(end[tp] - begin[tp] for tp in dlq))

    async def _lag(self, topics: list[str]) -> int:
        """Messages past the group's committed offset."""
        tps = [tp for topic in topics for tp in await self._publisher.partitions(topic)]
        end = await self._consumer.end_offsets(tps)
        begin = await self._consumer.beginning_offsets(tps)
        committed = await asyncio.gather(*(self._consumer.committed(tp) for tp in tps))
        return sum(
            max(end[tp] - (begin[tp] if done is None else done), 0)
            for tp, done in zip(tps, committed, strict=True)
        )

    async def close(self) -> None:
        # Leaves the group, so the partitions move at once instead of after the timeout.
        consumer, self._consumer = self._consumer, None
        try:
            if consumer is not None:
                await consumer.stop()
        finally:
            await self._publisher.close()
