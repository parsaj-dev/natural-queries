"""Story job queue: enqueue API and worker, on fakeredis with generation mocked."""

import asyncio

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings, get_settings
from app.providers import AllProvidersFailedError
from app.queue import client as queue_client
from app.queue import keys, producer, worker
from app.story import StoryGenerationError
from tests.test_story_endpoint import _fake_story

BODY = {"mode": "single", "elements": ["well_locations"], "skills": ["basic_select"]}


@pytest.fixture
def server():
    return fakeredis.FakeServer()


def aio(server):
    return fakeredis.FakeAsyncRedis(server=server, decode_responses=True)


@pytest.fixture
def api(server, monkeypatch):
    monkeypatch.setattr(get_settings(), "redis_url", "redis://fake")
    monkeypatch.setattr(queue_client, "_client", aio(server))
    # The context manager keeps one event loop for the async client across requests.
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def sync(server):
    return fakeredis.FakeRedis(server=server, decode_responses=True)


def cfg(**kw) -> Settings:
    base = dict(
        redis_url="redis://fake",
        story_job_backoff_base_seconds=0,
        story_job_visibility_timeout_seconds=60,
        story_job_max_attempts=3,
        cache_enabled=False,
    )
    return Settings(**{**base, **kw})


def stub_generate(monkeypatch, behaviours):
    """Each call pops the next behaviour: an exception to raise or a story to return."""
    calls = []

    async def fake(mode, elements, skills, difficulty, **kwargs):
        calls.append(kwargs)
        b = behaviours.pop(0) if len(behaviours) > 1 else behaviours[0]
        if isinstance(b, BaseException):
            raise b
        return b

    monkeypatch.setattr(worker, "generate_story", fake)
    return calls


async def seed(server, request=None, idem=None):
    r = aio(server)
    await worker.ensure_group(r)
    job_id, _ = await producer.enqueue(r, request or {**BODY, "difficulty": "beginner"}, idem, 600)
    return r, job_id


async def read_one(r, consumer):
    resp = await r.xreadgroup(keys.GROUP, consumer, {keys.STREAM: ">"}, count=1)
    return resp[0][1][0]


async def pending(r) -> int:
    return (await r.xpending(keys.STREAM, keys.GROUP))["pending"]


# API


def test_enqueue_returns_202_and_writes_stream(api, sync):
    resp = api.post("/story/jobs", json=BODY)
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]
    assert resp.json()["status"] == "queued"
    assert resp.headers["location"] == f"/story/jobs/{job_id}"
    entries = sync.xrange(keys.STREAM)
    assert [f["job_id"] for _, f in entries] == [job_id]
    assert sync.hget(keys.job_key(job_id), "status") == "queued"


def test_enqueue_same_idempotency_key_returns_same_job(api, sync):
    a = api.post("/story/jobs", json=BODY, headers={"Idempotency-Key": "k1"}).json()
    other = {**BODY, "skills": ["joins"]}
    b = api.post("/story/jobs", json=other, headers={"Idempotency-Key": "k1"}).json()
    assert a["job_id"] == b["job_id"]
    assert sync.xlen(keys.STREAM) == 1


def test_duplicate_reports_the_existing_jobs_status(api, sync):
    a = api.post("/story/jobs", json=BODY).json()
    sync.hset(keys.job_key(a["job_id"]), "status", "running")
    assert api.post("/story/jobs", json=BODY).json()["status"] == "running"


def test_enqueue_same_body_without_key_dedupes(api, sync):
    a = api.post("/story/jobs", json=BODY).json()
    reordered = {**BODY, "elements": ["well_locations"], "skills": ["basic_select"]}
    b = api.post("/story/jobs", json=reordered).json()
    c = api.post("/story/jobs", json={**BODY, "difficulty": "advanced"}).json()
    assert a["job_id"] == b["job_id"]
    assert c["job_id"] != a["job_id"]
    assert sync.xlen(keys.STREAM) == 2


def test_same_body_after_dead_job_starts_a_new_one(api, sync):
    a = api.post("/story/jobs", json=BODY).json()
    sync.hset(keys.job_key(a["job_id"]), "status", "dead")
    b = api.post("/story/jobs", json=BODY).json()
    assert b["job_id"] != a["job_id"] and b["status"] == "queued"
    assert sync.xlen(keys.STREAM) == 2


def test_enqueue_rejects_api_key_and_stores_nothing(api, sync):
    resp = api.post("/story/jobs", json={**BODY, "apiKey": "sk-secret"})
    assert resp.status_code == 422
    assert "never stored" in resp.json()["detail"]
    assert sync.dbsize() == 0


def test_enqueue_validates_like_story(api):
    assert api.post("/story/jobs", json={**BODY, "elements": []}).status_code == 422
    assert api.post("/story/jobs", json={**BODY, "skills": ["nope"]}).status_code == 422


def test_enqueue_503_when_queue_not_configured(monkeypatch):
    monkeypatch.setattr(get_settings(), "redis_url", "")
    with TestClient(main.app) as c:
        resp = c.post("/story/jobs", json=BODY)
        assert resp.status_code == 503
        assert resp.json() == {"detail": "job queue is not configured"}
        assert c.get("/story/jobs/abc").status_code == 503


def test_get_unknown_job_404(api):
    assert api.get("/story/jobs/nope").status_code == 404


def test_get_job_returns_result_after_worker_runs(api, server, monkeypatch):
    stub_generate(monkeypatch, [_fake_story()])
    job_id = api.post("/story/jobs", json=BODY).json()["job_id"]
    assert api.get(f"/story/jobs/{job_id}").json()["status"] == "queued"

    async def go():
        r = aio(server)
        await worker.ensure_group(r)
        await worker.run_once(r, "w1", cfg(), block_ms=0)

    asyncio.run(go())
    body = api.get(f"/story/jobs/{job_id}").json()
    assert body["status"] == "succeeded"
    assert body["result"]["title"] == "A Tale"
    assert body["finished_at"] and body["error"] is None


# Worker


def test_worker_success_stores_result_and_acks(server, monkeypatch):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        r, job_id = await seed(server)
        assert await worker.run_once(r, "w1", cfg(), block_ms=0) == 1
        job = await r.hgetall(keys.job_key(job_id))
        assert job["status"] == "succeeded" and '"A Tale"' in job["result"]
        assert await pending(r) == 0
        assert await r.exists(keys.lock_key(job_id)) == 0

    asyncio.run(go())
    assert "api_key" not in calls[0]


def test_worker_retries_then_succeeds(server, monkeypatch):
    stub_generate(monkeypatch, [AllProvidersFailedError(["down"]), _fake_story()])

    async def go():
        r, job_id = await seed(server)
        s = cfg()
        await worker.run_once(r, "w1", s, block_ms=0)
        job = await r.hgetall(keys.job_key(job_id))
        assert job["status"] == "retrying" and job["attempts"] == "1"
        assert await r.zscore(keys.DELAYED, job_id) is not None
        assert await pending(r) == 0
        # Backoff is 0 here, so the next iteration moves it back and runs it.
        await worker.run_once(r, "w1", s, block_ms=0)
        job = await r.hgetall(keys.job_key(job_id))
        assert job["status"] == "succeeded"
        assert await r.zcard(keys.DELAYED) == 0

    asyncio.run(go())


def test_delayed_job_is_not_moved_before_it_is_due(server, monkeypatch):
    stub_generate(monkeypatch, [StoryGenerationError(["bad sql"]), _fake_story()])

    async def go():
        r, job_id = await seed(server)
        s = cfg(story_job_backoff_base_seconds=30)
        await worker.run_once(r, "w1", s, block_ms=0)
        assert await worker.move_due(r) == 0
        assert await r.zcard(keys.DELAYED) == 1
        assert await worker.move_due(r, now=10**12) == 1

    asyncio.run(go())


def test_worker_dead_letters_after_max_attempts(server, monkeypatch):
    calls = stub_generate(monkeypatch, [AllProvidersFailedError(["down"])])

    async def go():
        r, job_id = await seed(server)
        s = cfg(story_job_max_attempts=3)
        for _ in range(5):
            await worker.run_once(r, "w1", s, block_ms=0)
        job = await r.hgetall(keys.job_key(job_id))
        assert job["status"] == "dead" and job["attempts"] == "3"
        assert "down" in job["error"]
        dlq = await r.xrange(keys.DLQ)
        assert len(dlq) == 1
        assert dlq[0][1]["job_id"] == job_id and dlq[0][1]["reason"] == "max_attempts"
        assert await pending(r) == 0 and await r.zcard(keys.DELAYED) == 0

    asyncio.run(go())
    assert len(calls) == 3


@pytest.mark.parametrize("bad", ["unknown_job", "bad_json", "no_job_id"])
def test_malformed_message_goes_straight_to_dlq(server, monkeypatch, bad):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        r = aio(server)
        await worker.ensure_group(r)
        if bad == "unknown_job":
            await r.xadd(keys.STREAM, {"job_id": "ghost"})
        elif bad == "no_job_id":
            await r.xadd(keys.STREAM, {"other": "x"})
        else:
            await r.hset(keys.job_key("j1"), mapping={"status": "queued", "request": "{nope"})
            await r.xadd(keys.STREAM, {"job_id": "j1"})
        await worker.run_once(r, "w1", cfg(), block_ms=0)
        dlq = await r.xrange(keys.DLQ)
        assert len(dlq) == 1 and dlq[0][1]["reason"] == "malformed"
        assert await pending(r) == 0
        if bad == "bad_json":
            assert await r.hget(keys.job_key("j1"), "status") == "dead"

    asyncio.run(go())
    assert calls == []


def test_duplicate_delivery_of_finished_job_is_acked_not_rerun(server, monkeypatch):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        r, job_id = await seed(server)
        await worker.run_once(r, "w1", cfg(), block_ms=0)
        assert len(calls) == 1
        await r.xadd(keys.STREAM, {"job_id": job_id})  # same job delivered again
        await worker.run_once(r, "w1", cfg(), block_ms=0)
        assert await pending(r) == 0

    asyncio.run(go())
    assert len(calls) == 1


def test_crashed_workers_message_is_claimed_and_completed(server, monkeypatch):
    stub_generate(monkeypatch, [_fake_story()])

    async def go():
        r, job_id = await seed(server)
        await read_one(r, "worker-a")  # A takes it and dies: delivered, never acked
        assert await pending(r) == 1

        # Within the visibility timeout nobody else touches it.
        assert await worker.run_once(r, "worker-b", cfg(), block_ms=0) == 0
        assert await pending(r) == 1

        # Past it, B claims the message and finishes the job.
        assert (
            await worker.run_once(r, "worker-b", cfg(story_job_visibility_timeout_seconds=0), 0)
            == 1
        )
        assert await r.hget(keys.job_key(job_id), "status") == "succeeded"
        assert await pending(r) == 0

    asyncio.run(go())


class Crash(BaseException):
    """Stands in for the process dying: not an Exception, so the worker cannot handle it."""


def test_job_that_keeps_killing_workers_is_dead_lettered(server, monkeypatch):
    calls = stub_generate(monkeypatch, [Crash()])

    async def go():
        r, job_id = await seed(server)
        s = cfg(story_job_visibility_timeout_seconds=0, story_job_max_attempts=3)
        await read_one(r, "dead-0")
        for _ in range(4):  # a crash is only noticed on the next delivery
            for msg_id, fields in await worker.claim_stalled(r, "w", s):
                try:
                    await worker.process_message(r, "w", msg_id, fields, s)
                except Crash:
                    await r.delete(keys.lock_key(job_id))  # lock would expire in real life
        job = await r.hgetall(keys.job_key(job_id))
        assert job["status"] == "dead"
        assert (await r.xrange(keys.DLQ))[0][1]["reason"] == "max_attempts"
        assert await pending(r) == 0

    asyncio.run(go())
    assert len(calls) == 3  # the fourth delivery is dead-lettered without running


def test_job_locked_by_another_worker_is_left_unacked(server, monkeypatch):
    calls = stub_generate(monkeypatch, [_fake_story()])

    async def go():
        r, job_id = await seed(server)
        await r.set(keys.lock_key(job_id), "other", px=60000)
        await worker.run_once(r, "w1", cfg(), block_ms=0)
        assert await pending(r) == 1

    asyncio.run(go())
    assert calls == []


def test_backoff_grows_and_is_capped():
    assert worker.backoff_delay(1, 2.0) < worker.backoff_delay(3, 2.0)
    assert worker.backoff_delay(1, 2.0) >= 2.0
    assert worker.backoff_delay(20, 2.0) == worker.BACKOFF_CAP_SECONDS
    assert worker.backoff_delay(2, 0) == 0


def test_labelled_worker_counters_exist_at_zero():
    # Without this, increase() misses the first dead letters and the alert stays quiet.
    from prometheus_client import REGISTRY

    for reason in ("max_attempts", "malformed"):
        labels = {"reason": reason}
        assert REGISTRY.get_sample_value("nq_story_jobs_dead_lettered_total", labels) is not None


# Embedded worker (the loop inside the API process)


def test_embedded_worker_processes_a_job_and_stops_on_cancel(server, monkeypatch):
    stub_generate(monkeypatch, [_fake_story()])

    async def go():
        r, job_id = await seed(server)
        task = asyncio.create_task(
            worker.run_embedded(cfg(story_worker_idle_block_seconds=1), r=aio(server))
        )
        for _ in range(200):
            if await r.hget(keys.job_key(job_id), "status") == "succeeded":
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await r.hget(keys.job_key(job_id), "status") == "succeeded"
        assert await pending(r) == 0

    asyncio.run(go())


def test_embedded_worker_cancelled_mid_job_leaves_it_recoverable(server, monkeypatch):
    started = asyncio.Event()

    async def slow(*args, **kwargs):
        started.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(worker, "generate_story", slow)

    async def go():
        r, job_id = await seed(server)
        task = asyncio.create_task(
            worker.run_embedded(cfg(story_worker_idle_block_seconds=1), r=aio(server))
        )
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()  # the host stops the web process mid-job
        with pytest.raises(asyncio.CancelledError):
            await task
        # Not acked and still "running": the next worker claims it after the timeout.
        assert await r.hget(keys.job_key(job_id), "status") == "running"
        assert await pending(r) == 1

    asyncio.run(go())


def test_idle_block_is_the_setting_unless_a_retry_is_due_sooner(server):
    async def go():
        r = aio(server)
        s = cfg(story_worker_idle_block_seconds=30)
        assert await worker.idle_block_ms(r, s, now=1000.0) == 30_000
        await r.zadd(keys.DELAYED, {"later": 1100.0, "soon": 1004.0})
        assert await worker.idle_block_ms(r, s, now=1000.0) == 4_000
        # Already due: a short block, never 0 (0 would mean "block forever").
        assert await worker.idle_block_ms(r, s, now=2000.0) == 50

    asyncio.run(go())


def test_idle_loop_skips_the_gauge_refresh(server, monkeypatch):
    refreshed = []

    async def spy(r):
        refreshed.append(1)

    monkeypatch.setattr(worker, "refresh_gauges", spy)

    async def go():
        r = aio(server)
        await worker.ensure_group(r)
        assert await worker.run_once(r, "w1", cfg(), block_ms=0, gauges=False) == 0
        assert refreshed == []
        await worker.run_once(r, "w1", cfg(), block_ms=0)
        assert refreshed == [1]

    asyncio.run(go())


def test_health_reports_where_jobs_run(api, monkeypatch):
    assert api.get("/health").json()["story_queue"] == "external"
    monkeypatch.setattr(get_settings(), "story_worker_embedded", True)
    assert api.get("/health").json()["story_queue"] == "embedded"
    monkeypatch.setattr(get_settings(), "redis_url", "")
    assert api.get("/health").json()["story_queue"] == "off"
