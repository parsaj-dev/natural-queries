"""Tests for the SQL generation HTTP endpoints (pipeline mocked)."""

import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app.pipeline import GenerationFailedError
from app.pipeline.models import Explanation, GenerationOutput, SqlBreakdownItem
from app.providers import AllProvidersFailedError

client = TestClient(main.app)


def _fake_output() -> GenerationOutput:
    return GenerationOutput(
        sql="SELECT Well_ID FROM Wells LIMIT 10",
        explanation=Explanation(
            reasoning=["pick the id"],
            sqlBreakdown=[SqlBreakdownItem(part="SELECT", explanation="columns")],
            concepts=["projection"],
        ),
        model="fake-model",
        provider="fake",
        attempts=1,
    )


def test_generate_returns_sql_and_explanation(monkeypatch):
    async def fake_generate(question, *, model=None, api_key=None, **kwargs):
        return _fake_output()

    monkeypatch.setattr(main, "generate_sql", fake_generate)
    resp = client.post("/generate", json={"question": "show wells"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["sql"].startswith("SELECT")
    assert body["explanation"]["sqlBreakdown"][0]["part"] == "SELECT"
    assert body["cached"] is False
    assert body["timings_ms"] == {}


def test_generate_passes_model_and_byo_key(monkeypatch):
    seen = {}

    async def fake_generate(question, *, model=None, api_key=None, **kwargs):
        seen["model"] = model
        seen["api_key"] = api_key
        return _fake_output()

    monkeypatch.setattr(main, "generate_sql", fake_generate)
    resp = client.post(
        "/generate",
        json={"question": "show wells", "model": "claude-sonnet-4-6", "apiKey": "user-key"},
    )
    assert resp.status_code == 200
    assert seen == {"model": "claude-sonnet-4-6", "api_key": "user-key"}


@pytest.mark.parametrize("path", ["/generate", "/generate/stream"])
def test_empty_question_is_422(path):
    resp = client.post(path, json={"question": "   "})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "question must not be empty"


@pytest.mark.parametrize("path", ["/generate", "/generate/stream"])
def test_overly_long_question_is_422(path):
    resp = client.post(path, json={"question": "a" * 5000})
    assert resp.status_code == 422
    assert "too long" in resp.json()["detail"]


def test_generation_failure_is_422(monkeypatch):
    async def fake_generate(question, *, model=None, api_key=None, **kwargs):
        raise GenerationFailedError("unknown column: Foo")

    monkeypatch.setattr(main, "generate_sql", fake_generate)
    resp = client.post("/generate", json={"question": "nonsense"})
    assert resp.status_code == 422
    assert "unknown column" in resp.json()["detail"]


def _parse_sse(body):
    assert body.endswith("\n\n")
    for message in body.removesuffix("\n\n").split("\n\n"):
        event, data = message.splitlines()
        assert event.startswith("event: ")
        assert data.startswith("data: ")
        yield event.removeprefix("event: "), json.loads(data.removeprefix("data: "))


def test_generate_stream_returns_sse(monkeypatch):
    async def fake_events(question, *, model=None, api_key=None, **kwargs):
        assert (question, model, api_key) == ("show wells", "fake-model", "user-key")
        yield {"type": "retrieval", "mode": "whole", "tables": 9, "ms": 1.0}
        yield {"type": "draft_started", "attempt": 1}
        yield {"type": "draft", "attempt": 1, "model": model, "provider": "fake", "ms": 2.0}
        for name in ("json", "parse", "read_only", "bind"):
            yield {"type": "check", "attempt": 1, "name": name, "ok": True, "error": None}
        yield {"type": "result", "output": _fake_output().model_dump()}

    monkeypatch.setattr(main, "generate_sql_events", fake_events)
    resp = client.post(
        "/generate/stream",
        json={"question": " show wells ", "model": "fake-model", "apiKey": "user-key"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].split(";")[0] == "text/event-stream"
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"
    messages = list(_parse_sse(resp.text))
    assert [name for name, _ in messages] == [
        "retrieval",
        "draft_started",
        "draft",
        "check",
        "check",
        "check",
        "check",
        "result",
    ]
    assert messages[-1][1] == {"type": "result", "output": _fake_output().model_dump()}


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (GenerationFailedError("unknown column: Foo"), 422),
        (AllProvidersFailedError(["fake provider unavailable"]), 502),
    ],
)
def test_generate_stream_ends_with_error(monkeypatch, failure, status):
    async def fake_events(question, **kwargs):
        yield {"type": "draft_started", "attempt": 1}
        raise failure

    monkeypatch.setattr(main, "generate_sql_events", fake_events)
    resp = client.post("/generate/stream", json={"question": "show wells"})
    assert resp.status_code == 200
    assert list(_parse_sse(resp.text)) == [
        ("draft_started", {"type": "draft_started", "attempt": 1}),
        ("error", {"status": status, "detail": str(failure)}),
    ]
