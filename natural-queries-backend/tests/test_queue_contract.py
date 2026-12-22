"""The queue's guarantees, checked the same way on Redis and on Kafka.

Every test that takes ``backend`` runs once per backend, against the same assertions.
Redis runs on fakeredis, or on a real server when TEST_REDIS_URL is set. Kafka is never
faked: those runs need TEST_KAFKA_BOOTSTRAP_SERVERS and are skipped without it. CI sets
both (see the ``queue`` job in backend-ci.yml), and an unreachable broker fails there.

    docker run -d -p 9092:9092 redpandadata/redpanda:v26.1.22 redpanda start \
      --mode dev-container --smp 1 --kafka-addr 0.0.0.0:9092 --advertise-kafka-addr localhost:9092
    docker run -d -p 6379:6379 redis:7.4-alpine
    TEST_REDIS_URL=redis://localhost:6379/15 TEST_KAFKA_BOOTSTRAP_SERVERS=localhost:9092 \
      uv run --extra kafka pytest -n 6 tests/test_queue_contract.py

The databases on that Redis are emptied before each test (one per -n process), so only a
local one is accepted.
"""

import asyncio
import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
import uuid
from urllib.parse import urlsplit

import fakeredis
import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient

from app import main
from app.config import Settings, get_settings
from app.providers import AllProvidersFailedError
from app.queue import client as queue_client
from app.queue import keys, producer, worker
from app.queue.broker import QueueUnavailable
from tests.test_story_endpoint import _fake_story

REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
if REDIS_URL and (_n := os.environ.get("PYTEST_XDIST_WORKER", "").removeprefix("gw")):
    # Parallel test processes (-n) each empty their own database, never a neighbour's.
    REDIS_URL = f"{REDIS_URL.rsplit('/', 1)[0]}/{int(_n) + 1}"
KAFKA = os.environ.get("TEST_KAFKA_BOOTSTRAP_SERVERS", "")
REQUEST = {
    "mode": "single",
    "elements": ["well_locations"],
    "skills": ["basic_select"],
    "difficulty": "beginner",
}
DOWN = AllProvidersFailedError(["down"])

needs_kafka = pytest.mark.skipif(not KAFKA, reason="TEST_KAFKA_BOOTSTRAP_SERVERS is not set")
needs_redis = pytest.mark.skipif(not REDIS_URL, reason="TEST_REDIS_URL is not set")


@pytest.fixture(params=["redis", pytest.param("kafka", marks=needs_kafka)])
def backend(request):
    return request.param


class Queue:
    """One test's queue: its settings, its Redis and as many workers as it asks for."""

    def __init__(self, backend: str, **settings) -> None:
        self.backend = backend
        self.settings = Settings(
            **{
                "redis_url": REDIS_URL or "redis://fake",
                "story_queue_backend": backend,
                "kafka_bootstrap_servers": KAFKA,
                "kafka_topic_prefix": f"t{uuid.uuid4().hex[:10]}",
                "kafka_partitions": 1,
                "story_job_backoff_base_seconds": 0,
                "story_job_visibility_timeout_seconds": 60,
                "story_job_max_attempts": 3,
                "cache_enabled": False,
                **settings,
            }
        )
        self.brokers = []
        self.publisher = None

    async def __aenter__(self):
        if REDIS_URL:
            assert urlsplit(REDIS_URL).hostname in ("localhost", "127.0.0.1")
            self.r = aioredis.from_url(REDIS_URL, decode_responses=True)
            await self.r.flushdb()
        else:
            self.r = fakeredis.FakeAsyncRedis(decode_responses=True)
        if self.backend == "kafka":
            from app.queue.kafka_broker import KafkaPublisher

            self.publisher = KafkaPublisher(self.settings)
        return self

    async def __aexit__(self, *exc):
        for broker in self.brokers:
            await broker.close()
        if self.publisher:
            await self.publisher.close()
            await self._delete_topics()
        await self.r.aclose()

    async def _delete_topics(self):
        from aiokafka.admin import AIOKafkaAdminClient

        from app.queue.kafka_broker import Topics

        topics = Topics(self.settings.kafka_topic_prefix)
        admin = AIOKafkaAdminClient(bootstrap_servers=KAFKA)
        await admin.start()
        await admin.delete_topics([topics.jobs, topics.dlq, *topics.retries])
        await admin.close()

    async def worker(self, name="w1"):
        broker = worker.make_broker(self.r, name, self.settings)
        await broker.setup()
        self.brokers.append(broker)
        return broker

    async def enqueue(self, idem=None) -> str:
        job_id, _ = await producer.enqueue(
            self.r, REQUEST, idem or uuid.uuid4().hex, 600, self.publisher
        )
        return job_id

    async def send(self, fields: dict[str, str]) -> None:
        """Put a message on the queue without a job record."""
        if self.publisher:
            await self.publisher.publish(fields)
        else:
            await self.r.xadd(keys.STREAM, fields)

    async def job(self, job_id) -> dict[str, str]:
        return await self.r.hgetall(keys.job_key(job_id))

    async def step(self, broker, name="w1", block_ms=100) -> int:
        return await worker.run_once(
            self.r, name, self.settings, block_ms=block_ms, gauges=False, broker=broker
        )

    async def run_until(self, broker, done, timeout=20.0) -> None:
        """Run the worker loop until ``done()`` is true."""
        deadline = time.monotonic() + timeout
        while not await done():
            assert time.monotonic() < deadline, "the queue did not get there in time"
            await self.step(broker)

    async def run_until_status(self, broker, job_id, status, timeout=20.0) -> dict[str, str]:
        async def done():
            return (await self.job(job_id))["status"] == status

        await self.run_until(broker, done, timeout)
        return await self.job(job_id)

    async def settle(self, broker, seconds=1.5) -> None:
        """Keep the worker running, to catch anything that is wrongly delivered again."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            await self.step(broker)

    async def dead_letters(self) -> list[dict[str, str]]:
        if self.backend == "redis":
            return [fields for _, fields in await self.r.xrange(keys.DLQ)]
        from aiokafka import AIOKafkaConsumer

        consumer = AIOKafkaConsumer(
            f"{self.settings.kafka_topic_prefix}.dlq",
            bootstrap_servers=KAFKA,
            auto_offset_reset="earliest",
        )
        await consumer.start()
        try:
            got = await consumer.getmany(timeout_ms=1500)
            return [json.loads(rec.value) for records in got.values() for rec in records]
        finally:
            await consumer.stop()


def stub_generate(monkeypatch, behaviours):
    """Each call pops the next behaviour: an exception to raise or a story to return."""
    calls = []

    async def fake(*args, **kwargs):
        calls.append(time.time())
        b = behaviours.pop(0) if len(behaviours) > 1 else behaviours[0]
        if isinstance(b, BaseException):
            raise b
        return b

    monkeypatch.setattr(worker, "generate_story", fake)
    return calls


# Success, retries, dead letters


def test_success_is_acked_and_not_delivered_again(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        async with Queue(backend) as q:
            job_id = await q.enqueue()  # before any worker exists: it must not be missed
            w = await q.worker()
            job = await q.run_until_status(w, job_id, "succeeded")
            assert '"A Tale"' in job["result"] and job["attempts"] == "0"
            await q.settle(w)
            stats = await w.stats()
            assert (stats.depth, stats.delayed, stats.dead) == (0, 0, 0)
            assert await q.r.exists(keys.lock_key(job_id)) == 0

    asyncio.run(go())
    assert len(calls) == 1


def test_failed_job_is_retried_then_succeeds(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [DOWN, _fake_story()])

    async def go():
        async with Queue(backend) as q:
            job_id = await q.enqueue()
            w = await q.worker()
            job = await q.run_until_status(w, job_id, "succeeded")
            assert job["attempts"] == "1"
            stats = await w.stats()
            assert (stats.depth, stats.delayed, stats.dead) == (0, 0, 0)

    asyncio.run(go())
    assert len(calls) == 2


def test_retry_waits_out_its_backoff(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [DOWN, _fake_story()])

    async def go():
        async with Queue(backend, story_job_backoff_base_seconds=2) as q:
            job_id = await q.enqueue()
            w = await q.worker()
            await q.run_until_status(w, job_id, "retrying")
            # The failed message itself is done with; the retry is waiting.
            stats = await w.stats()
            assert (stats.depth, stats.delayed) == (0, 1)
            await q.run_until_status(w, job_id, "succeeded")

    asyncio.run(go())
    assert 1.99 <= calls[1] - calls[0] < 6


def test_a_long_backoff_does_not_hold_up_a_short_one(backend):
    async def go():
        async with Queue(backend) as q:
            w = await q.worker()
            for job_id in ("late", "soon"):
                await q.r.hset(keys.job_key(job_id), "status", "retrying")
            await w.retry("late", {"job_id": "late"}, attempt=3, delay=30)
            await w.retry("soon", {"job_id": "soon"}, attempt=1, delay=0.5)
            deadline = time.monotonic() + 10
            got = []
            while not got and time.monotonic() < deadline:
                got = await w.recover() + await w.receive(100)
            assert [msg.fields["job_id"] for msg in got] == ["soon"]

    asyncio.run(go())


def test_job_is_dead_lettered_after_max_attempts(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [DOWN])

    async def go():
        async with Queue(backend) as q:
            job_id = await q.enqueue()
            w = await q.worker()
            job = await q.run_until_status(w, job_id, "dead")
            assert job["attempts"] == "3" and "down" in job["error"]
            await q.settle(w)
            stats = await w.stats()
            assert (stats.depth, stats.delayed, stats.dead) == (0, 0, 1)
            (entry,) = await q.dead_letters()
            assert entry["job_id"] == job_id and entry["reason"] == "max_attempts"
            assert "down" in entry["error"]

    asyncio.run(go())
    assert len(calls) == 3


@pytest.mark.parametrize("bad", ["unknown_job", "no_job_id", "bad_request"])
def test_malformed_message_is_dead_lettered_and_the_next_job_runs(backend, monkeypatch, bad):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        async with Queue(backend) as q:
            if bad == "bad_request":
                await q.r.hset(keys.job_key("j1"), mapping={"status": "queued", "request": "{no"})
            await q.send({"other": "x"} if bad == "no_job_id" else {"job_id": "j1"})
            good = await q.enqueue()
            w = await q.worker()
            await q.run_until_status(w, good, "succeeded")
            (entry,) = await q.dead_letters()
            assert entry["reason"] == "malformed"
            if bad == "bad_request":
                assert (await q.job("j1"))["status"] == "dead"

    asyncio.run(go())
    assert len(calls) == 1


# Duplicates


def test_second_copy_of_a_finished_job_is_not_run(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        async with Queue(backend) as q:
            job_id = await q.enqueue()
            await q.send({"job_id": job_id})
            w = await q.worker()
            await q.run_until_status(w, job_id, "succeeded")
            await q.settle(w)
            assert (await w.stats()).depth == 0

    asyncio.run(go())
    assert len(calls) == 1


def fail_first_ack(broker, monkeypatch):
    real, failed = broker.ack, []

    async def ack(msg_id):
        if not failed:
            failed.append(msg_id)
            raise QueueUnavailable("lost connection before the ack")
        await real(msg_id)

    monkeypatch.setattr(broker, "ack", ack)


def test_lost_ack_after_success_does_not_run_the_job_twice(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        async with Queue(backend, story_job_visibility_timeout_seconds=1) as q:
            job_id = await q.enqueue()
            w = await q.worker()
            fail_first_ack(w, monkeypatch)
            with pytest.raises(QueueUnavailable):
                await q.run_until_status(w, job_id, "never", timeout=10)
            assert (await w.stats()).depth == 1  # still owed to somebody

            async def acked():
                return (await w.stats()).depth == 0

            await q.run_until(w, acked)

    asyncio.run(go())
    assert len(calls) == 1


def test_lost_ack_after_scheduling_a_retry_neither_loses_nor_reruns(backend, monkeypatch):
    # Two copies of the job exist now: the unacked message and the scheduled retry.
    calls = stub_generate(monkeypatch, [DOWN, _fake_story()])

    async def go():
        async with Queue(backend, story_job_visibility_timeout_seconds=1) as q:
            job_id = await q.enqueue()
            w = await q.worker()
            fail_first_ack(w, monkeypatch)
            with pytest.raises(QueueUnavailable):
                await q.run_until_status(w, job_id, "never", timeout=10)
            await q.run_until_status(w, job_id, "succeeded")

            async def drained():
                stats = await w.stats()
                return stats.depth == 0 and stats.delayed == 0

            await q.run_until(w, drained)
            assert (await w.stats()).dead == 0

    asyncio.run(go())
    assert len(calls) == 2


# Locks and crashes


def test_job_locked_by_another_worker_waits_and_is_not_lost(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        async with Queue(backend, story_job_visibility_timeout_seconds=1) as q:
            job_id = await q.enqueue()
            await q.r.set(keys.lock_key(job_id), "other", px=60_000)
            w = await q.worker()
            await q.settle(w, 2.5)
            assert calls == [] and (await w.stats()).depth == 1
            await q.r.delete(keys.lock_key(job_id))
            await q.run_until_status(w, job_id, "succeeded")

    asyncio.run(go())
    assert len(calls) == 1


class Crash(BaseException):
    """Stands in for the process dying: not an Exception, so the worker cannot handle it."""


def test_job_that_keeps_killing_workers_is_dead_lettered(backend, monkeypatch):
    calls = stub_generate(monkeypatch, [Crash()])

    async def go():
        async with Queue(backend, story_job_visibility_timeout_seconds=0) as q:
            job_id = await q.enqueue()
            w = await q.worker()
            deadline = time.monotonic() + 20
            while (await q.job(job_id))["status"] != "dead":
                assert time.monotonic() < deadline
                with contextlib.suppress(Crash):
                    await q.step(w)
            (entry,) = await q.dead_letters()
            assert entry["reason"] == "max_attempts"
            assert (await w.stats()).depth == 0

    asyncio.run(go())
    assert len(calls) == 3  # the next delivery is dead-lettered without running


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_worker_process(q: Queue, **env) -> subprocess.Popen:
    s = q.settings
    return subprocess.Popen(
        [sys.executable, "-m", "tests.queue_worker_process"],
        env={
            **os.environ,
            "REDIS_URL": REDIS_URL,
            "STORY_QUEUE_BACKEND": s.story_queue_backend,
            "KAFKA_BOOTSTRAP_SERVERS": s.kafka_bootstrap_servers,
            "KAFKA_TOPIC_PREFIX": s.kafka_topic_prefix,
            "KAFKA_PARTITIONS": str(s.kafka_partitions),
            "STORY_JOB_VISIBILITY_TIMEOUT_SECONDS": str(s.story_job_visibility_timeout_seconds),
            "WORKER_METRICS_PORT": str(_free_port()),
            **env,
        },
    )


@needs_redis
def test_job_survives_a_worker_killed_in_the_middle_of_it(backend):
    """Two real processes: SIGKILL the first while it holds the job, and the second does it."""

    async def wait_for(q, job_id, status, timeout):
        deadline = time.monotonic() + timeout
        while (await q.job(job_id))["status"] != status:
            assert time.monotonic() < deadline, f"never reached {status}: {await q.job(job_id)}"
            await asyncio.sleep(0.1)

    async def go():
        async with Queue(backend, story_job_visibility_timeout_seconds=6) as q:
            job_id = await q.enqueue()
            first = start_worker_process(q, HANG="1")
            second = None
            try:
                await wait_for(q, job_id, "running", 30)
                first.send_signal(signal.SIGKILL)
                assert first.wait(5) == -signal.SIGKILL
                assert (await q.job(job_id))["status"] == "running"  # nobody cleaned up

                second = start_worker_process(q)
                await wait_for(q, job_id, "succeeded", 45)
                job = await q.job(job_id)
                assert job["attempts"] == "1"  # the crash counts as an attempt
                second.terminate()
                assert second.wait(15) == 0
            finally:
                for p in (first, second):
                    if p is not None and p.poll() is None:
                        p.kill()
                        p.wait()
            stats = await (await q.worker()).stats()
            assert (stats.depth, stats.delayed, stats.dead) == (0, 0, 0)

    asyncio.run(go())


# Order


def test_jobs_run_in_the_order_they_were_queued(backend, monkeypatch):
    """Holds on Kafka because this queue has one partition; see the next test."""
    order = []

    async def go():
        async with Queue(backend) as q:
            w = await q.worker()
            ids = [await q.enqueue() for _ in range(6)]
            real = worker.process_message

            async def spy(r, consumer, msg_id, fields, settings, broker=None):
                order.append(fields["job_id"])
                return await real(r, consumer, msg_id, fields, settings, broker)

            monkeypatch.setattr(worker, "process_message", spy)
            await q.run_until_status(w, ids[-1], "succeeded")
            assert order == ids

    stub_generate(monkeypatch, [_fake_story()])
    asyncio.run(go())


# Only Kafka has these


@needs_kafka
def test_kafka_keeps_a_job_in_one_partition_and_order_only_within_it(monkeypatch):
    stub_generate(monkeypatch, [_fake_story()])

    async def go():
        async with Queue("kafka", kafka_partitions=3) as q:
            w = await q.worker()
            ids = [await q.enqueue() for _ in range(12)]
            seen: dict[str, list[tuple[int, str]]] = {}
            while sum(map(len, seen.values())) < 12:
                for msg in await w.receive(500):
                    _, partition, offset = msg.id.rsplit(":", 2)
                    seen.setdefault(partition, []).append((int(offset), msg.fields["job_id"]))
                    await w.ack(msg.id)
            assert len(seen) > 1
            for messages in seen.values():
                assert messages == sorted(messages)
                positions = [ids.index(job_id) for _, job_id in messages]
                assert positions == sorted(positions)

    asyncio.run(go())


@needs_kafka
def test_kafka_worker_joining_mid_job_does_not_run_it_twice(monkeypatch):
    """A join takes every partition back, including the one whose job is running."""
    running, release, calls = asyncio.Event(), asyncio.Event(), []

    async def slow(*args, **kwargs):
        calls.append(1)
        running.set()
        await release.wait()
        return _fake_story()

    monkeypatch.setattr(worker, "generate_story", slow)

    async def go():
        async with Queue("kafka", kafka_partitions=2, story_job_visibility_timeout_seconds=6) as q:
            ids = [await q.enqueue() for _ in range(4)]
            stop = asyncio.Event()

            async def loop(broker, name):
                while not stop.is_set():
                    await q.step(broker, name)

            tasks = [asyncio.create_task(loop(await q.worker("a"), "a"))]
            await asyncio.wait_for(running.wait(), 20)
            tasks.append(asyncio.create_task(loop(await q.worker("b"), "b")))
            await asyncio.sleep(3)
            release.set()
            deadline = time.monotonic() + 30
            while any([(await q.job(i))["status"] != "succeeded" for i in ids]):
                assert time.monotonic() < deadline
                await asyncio.sleep(0.1)
            await asyncio.sleep(1.5)
            stop.set()
            await asyncio.gather(*tasks)
            assert (await q.brokers[0].stats()).depth == 0
            assert [(await q.job(i))["attempts"] for i in ids] == ["0"] * 4

    asyncio.run(go())
    assert len(calls) == 4


@needs_kafka
def test_kafka_long_job_keeps_its_partition(monkeypatch):
    """Longer than both the session timeout (6 s) and the poll limit (12 s) here."""
    calls, revoked = [], []

    async def slow(*args, **kwargs):
        calls.append(1)
        await asyncio.sleep(14)
        return _fake_story()

    monkeypatch.setattr(worker, "generate_story", slow)

    async def go():
        async with Queue("kafka", story_job_visibility_timeout_seconds=6) as q:
            job_id = await q.enqueue()
            w = await q.worker()
            monkeypatch.setattr(w, "on_partitions_revoked", revoked.append)
            await q.run_until_status(w, job_id, "succeeded", timeout=30)
            assert revoked == []
            assert (await w.stats()).depth == 0

    asyncio.run(go())
    assert len(calls) == 1


@needs_kafka
def test_kafka_bytes_that_are_not_json_are_dead_lettered(monkeypatch):
    stub_generate(monkeypatch, [_fake_story()])

    async def go():
        async with Queue("kafka") as q:
            kafka = await q.publisher.start()
            await kafka.send_and_wait(f"{q.settings.kafka_topic_prefix}.jobs", b"\xff not json")
            good = await q.enqueue()
            w = await q.worker()
            await q.run_until_status(w, good, "succeeded")
            (entry,) = await q.dead_letters()
            assert entry["reason"] == "malformed" and "not json" in entry["raw"]

    asyncio.run(go())


@needs_kafka
def test_api_and_embedded_worker_on_kafka(monkeypatch):
    stub_generate(monkeypatch, [_fake_story()])
    s = get_settings()
    prefix = f"t{uuid.uuid4().hex[:10]}"
    for name, value in {
        "redis_url": "redis://fake",
        "story_queue_backend": "kafka",
        "kafka_bootstrap_servers": KAFKA,
        "kafka_topic_prefix": prefix,
        "kafka_partitions": 1,
        "story_worker_embedded": True,
        "story_worker_idle_block_seconds": 1,
    }.items():
        monkeypatch.setattr(s, name, value)
    server = fakeredis.FakeServer()
    monkeypatch.setattr(
        aioredis,
        "from_url",
        lambda *a, **kw: fakeredis.FakeAsyncRedis(server=server, decode_responses=True),
    )
    with TestClient(main.app) as c:
        assert c.get("/health").json()["story_queue"] == "embedded"
        accepted = c.post("/story/jobs", json=REQUEST)
        assert accepted.status_code == 202
        deadline = time.monotonic() + 20
        while (body := c.get(accepted.headers["location"]).json())["status"] != "succeeded":
            assert time.monotonic() < deadline, body
            time.sleep(0.1)
        assert body["result"]["title"] == "A Tale"


# Choosing the backend (no broker needed)


def test_redis_is_the_default_and_kafka_needs_an_address():
    assert Settings.model_fields["story_queue_backend"].default == "redis"
    assert queue_client.queue_configured(Settings(redis_url="redis://x"))
    kafka = {"story_queue_backend": "kafka", "kafka_bootstrap_servers": ""}
    assert not queue_client.queue_configured(Settings(redis_url="redis://x", **kafka))
    kafka["kafka_bootstrap_servers"] = "localhost:9092"
    assert queue_client.queue_configured(Settings(redis_url="redis://x", **kafka))
    # Job records live in Redis with either backend.
    assert not queue_client.queue_configured(Settings(redis_url="", **kafka))


def test_redis_setup_never_imports_the_kafka_client():
    code = (
        "import sys, app.main, app.queue.worker as w; from app.config import Settings; "
        "w.make_broker(None, 'w', Settings()); sys.exit('aiokafka' in sys.modules)"
    )
    env = {**os.environ, "STORY_QUEUE_BACKEND": "redis"}
    assert subprocess.run([sys.executable, "-c", code], env=env).returncode == 0


def test_job_that_could_not_be_published_is_not_left_queued():
    """The record is in Redis and the message is not: the next request must start over."""

    class Down:
        async def publish(self, fields):
            raise QueueUnavailable("no broker")

    async def go():
        r = fakeredis.FakeAsyncRedis(decode_responses=True)
        with pytest.raises(QueueUnavailable):
            await producer.enqueue(r, REQUEST, "k", 600, Down())
        (key,) = [k async for k in r.scan_iter(keys.JOB_PREFIX + "*")]
        assert await r.hget(key, "status") == "dead"
        _, created = await producer.enqueue(r, REQUEST, "k", 600)
        assert created

    asyncio.run(go())
