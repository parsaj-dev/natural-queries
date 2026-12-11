"""Tests for the generate -> validate -> repair loop, with a fake provider."""

import asyncio
import json

import pytest

from app.cache import LRUCache
from app.pipeline import GenerationFailedError, generate_sql, generate_sql_events
from app.pipeline import generate as generate_mod
from app.providers.router import GenerationResult
from app.retrieval import KeywordRetriever
from app.schema import get_schema


def _reply(sql: str) -> str:
    return json.dumps(
        {
            "sql": sql,
            "reasoning": ["step one"],
            "sqlBreakdown": [{"part": "SELECT", "explanation": "pick columns"}],
            "concepts": ["projection"],
        }
    )


class FakeGenerate:
    """Stand-in for app.providers.generate that replays canned replies."""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.calls = 0

    async def __call__(self, system, messages, *, model=None, api_key=None, **kwargs):
        text = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return GenerationResult(text=text, model="fake-model", provider="fake")


def _run(monkeypatch, fake, **kwargs):
    monkeypatch.setattr(generate_mod, "provider_generate", fake)
    return asyncio.run(generate_sql("show me the wells", **kwargs))


def _run_events(monkeypatch, fake, **kwargs):
    monkeypatch.setattr(generate_mod, "provider_generate", fake)

    async def collect():
        return [event async for event in generate_sql_events("show me the wells", **kwargs)]

    return asyncio.run(collect())


def test_valid_first_try(monkeypatch):
    fake = FakeGenerate(_reply("SELECT Well_ID FROM Wells LIMIT 10"))
    out = _run(monkeypatch, fake)
    assert out.attempts == 1
    assert "Wells" in out.sql
    assert out.explanation.concepts == ["projection"]


def test_repairs_invalid_sql_then_succeeds(monkeypatch):
    fake = FakeGenerate(
        _reply("SELECT * FROM Aquifers"),  # unknown table, fails validation
        _reply("SELECT Well_ID FROM Wells LIMIT 10"),  # valid
    )
    out = _run(monkeypatch, fake)
    assert out.attempts == 2


def test_recovers_from_non_json_reply(monkeypatch):
    fake = FakeGenerate(
        "Sure! Here is your query.",  # not JSON
        _reply("SELECT Well_ID FROM Wells LIMIT 10"),
    )
    out = _run(monkeypatch, fake)
    assert out.attempts == 2


def test_gives_up_after_max_attempts(monkeypatch):
    fake = FakeGenerate(_reply("SELECT * FROM Aquifers"))  # always invalid
    monkeypatch.setattr(generate_mod, "provider_generate", fake)
    with pytest.raises(GenerationFailedError):
        asyncio.run(generate_sql("q", max_attempts=2))
    assert fake.calls == 2


def test_first_try_events(monkeypatch):
    fake = FakeGenerate(_reply("SELECT Well_ID FROM Wells LIMIT 10"))
    events = _run_events(monkeypatch, fake)
    assert [event["type"] for event in events] == [
        "retrieval",
        "draft_started",
        "draft",
        "check",
        "check",
        "check",
        "check",
        "result",
    ]
    retrieval, started, draft, *checks, result = events
    assert retrieval["mode"] == "whole"
    assert retrieval["tables"] == len(get_schema().tables)
    assert started["attempt"] == draft["attempt"] == 1
    assert (draft["model"], draft["provider"]) == ("fake-model", "fake")
    assert checks == [
        {"type": "check", "attempt": 1, "name": name, "ok": True, "error": None}
        for name in ("json", "parse", "read_only", "bind")
    ]
    assert result["output"]["cached"] is False
    timings = result["output"]["timings_ms"]
    assert set(timings) == {"retrieval", "llm", "validate", "total"}
    assert timings["retrieval"] == retrieval["ms"]
    assert timings["llm"] == draft["ms"]
    assert all(isinstance(ms, float) and ms >= 0 for ms in timings.values())


def test_repair_events(monkeypatch):
    fake = FakeGenerate(
        _reply("SELECT * FROM Aquifers"),
        _reply("SELECT Well_ID FROM Wells LIMIT 10"),
    )
    retriever = KeywordRetriever()
    events = _run_events(monkeypatch, fake, retriever=retriever)
    assert events[0]["mode"] == "keyword"
    assert events[0]["tables"] == len(retriever.select("show me the wells"))
    assert events[6:9] == [
        {
            "type": "check",
            "attempt": 1,
            "name": "bind",
            "ok": False,
            "error": "unknown table: Aquifers",
        },
        {"type": "repair", "attempt": 1, "error": "unknown table: Aquifers"},
        {"type": "draft_started", "attempt": 2},
    ]
    checks = [event for event in events if event["type"] == "check"]
    assert [(event["attempt"], event["name"], event["ok"]) for event in checks] == [
        (1, "json", True),
        (1, "parse", True),
        (1, "read_only", True),
        (1, "bind", False),
        (2, "json", True),
        (2, "parse", True),
        (2, "read_only", True),
        (2, "bind", True),
    ]
    assert events[-1]["type"] == "result"
    output = events[-1]["output"]
    assert output["attempts"] == 2
    assert output["timings_ms"]["llm"] == sum(e["ms"] for e in events if e["type"] == "draft")


@pytest.mark.parametrize(
    ("reply", "checks"),
    [
        ("no JSON here", ["json"]),
        (_reply("SELECT ("), ["json", "parse"]),
        (_reply("DELETE FROM Wells"), ["json", "parse", "read_only"]),
    ],
)
def test_failed_attempt_stops_at_first_failed_check(monkeypatch, reply, checks):
    fake = FakeGenerate(reply, _reply("SELECT 1"))
    events = _run_events(monkeypatch, fake)
    observed = [e for e in events if e["type"] == "check" and e["attempt"] == 1]
    assert [e["name"] for e in observed] == checks
    assert [e["ok"] for e in observed] == [True] * (len(checks) - 1) + [False]
    assert observed[-1]["error"]


def test_cache_hit_events(monkeypatch):
    monkeypatch.setattr(generate_mod, "_RESULT_CACHE", LRUCache())
    fake = FakeGenerate(_reply("SELECT Well_ID FROM Wells LIMIT 10"))
    fresh = _run(monkeypatch, fake, use_cache=True)
    events = _run_events(monkeypatch, fake, use_cache=True)
    assert events == [
        {"type": "cached"},
        {"type": "result", "output": fresh.model_dump() | {"cached": True}},
    ]
    assert fresh.cached is False
    assert fake.calls == 1


def test_malformed_explanation_parts_are_dropped_not_fatal():
    """A model that mislabels one breakdown key still gave good SQL."""
    from app.pipeline.generate import _parse_candidate

    sql, explanation = _parse_candidate(
        '{"sql": "SELECT 1", "reasoning": ["one", 2], "concepts": "joins",'
        ' "sqlBreakdown": [{"part": "SELECT 1", "expression": "wrong key"},'
        ' {"part": "SELECT 1", "explanation": "a constant"}, "junk"]}'
    )
    assert sql == "SELECT 1"
    assert explanation.reasoning == ["one"]
    assert explanation.concepts == []
    assert [item.explanation for item in explanation.sqlBreakdown] == ["a constant"]
