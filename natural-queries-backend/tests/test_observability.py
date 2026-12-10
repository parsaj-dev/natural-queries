"""Tests for /metrics and the opt-in tracing setup."""

import asyncio
import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main
from app.pipeline import generate as gen
from app.pipeline.generate import generate_sql
from app.providers.router import GenerationResult
from app.tracing import setup_tracing

client = TestClient(main.app)


def test_metrics_endpoint_exposes_http_and_domain_metrics(monkeypatch):
    client.get("/health")
    client.post("/generate", json={"question": ""})  # a 422 to label

    async def fake_provider(system, messages, **kwargs):
        return GenerationResult(
            text=json.dumps({"sql": "SELECT Well_ID FROM Wells LIMIT 1"}),
            model="m",
            provider="fake",
        )

    monkeypatch.setattr(gen, "provider_generate", fake_provider)
    asyncio.run(generate_sql("metrics test question", use_cache=True))
    asyncio.run(generate_sql("metrics test question", use_cache=True))  # cache hit

    resp = client.get("/metrics")
    assert resp.status_code == 200
    body = resp.text
    assert 'http_requests_total{method="GET",route="/health",status="200"}' in body
    assert 'route="/generate",status="422"' in body
    for name in (
        "http_request_duration_seconds_bucket",
        "nq_llm_calls_total",
        "nq_sql_validation_failures_total",
        "nq_repair_iterations_bucket",
        'nq_cache_lookups_total{result="hit"}',
        'nq_cache_lookups_total{result="miss"}',
    ):
        assert name in body, name


def test_repair_loop_is_counted(monkeypatch):
    replies = iter(["not json", json.dumps({"sql": "SELECT Well_ID FROM Wells LIMIT 1"})])

    async def fake_provider(system, messages, **kwargs):
        return GenerationResult(text=next(replies), model="m", provider="fake")

    monkeypatch.setattr(gen, "provider_generate", fake_provider)
    out = asyncio.run(generate_sql("repair metrics question"))
    assert out.attempts == 2
    assert 'nq_sql_validation_failures_total{kind="parse"}' in client.get("/metrics").text


def test_tracing_is_a_noop_without_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    app = FastAPI()
    assert setup_tracing(app) is False
    assert not hasattr(app, "_is_instrumented_by_opentelemetry")


def test_log_lines_carry_trace_id_only_inside_a_span(caplog):
    from opentelemetry.sdk.trace import TracerProvider

    from app.observability import _JsonFormatter

    record = logging.LogRecord("natural_queries", logging.INFO, "f", 1, "hi", None, None)
    assert "trace_id" not in json.loads(_JsonFormatter().format(record))

    tracer = TracerProvider().get_tracer("t")
    with tracer.start_as_current_span("s") as span:
        line = json.loads(_JsonFormatter().format(record))
    assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")
