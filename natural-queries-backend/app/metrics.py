"""Prometheus metrics: HTTP traffic plus the domain signals of the pipeline.

We use ``prometheus_client`` directly rather than prometheus-fastapi-instrumentator:
the domain metrics (LLM calls, repair loops, cache) need hand-placed counters
anyway, so one small ASGI middleware for HTTP keeps everything in one idiom with
one fewer dependency.

Label discipline: labels are bounded sets (route *templates*, provider names,
outcomes). Never label by raw path, question text, or model-supplied strings.
"""

import time

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests handled.", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "route", "status"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
)

LLM_CALLS = Counter(
    "nq_llm_calls_total", "LLM provider calls.", ["provider", "outcome"]
)  # outcome: success | error
LLM_LATENCY = Histogram(
    "nq_llm_call_duration_seconds",
    "LLM provider call latency in seconds.",
    ["provider"],
    buckets=(0.25, 0.5, 1, 2, 4, 8, 16, 32, 64),
)

# kind: parse (model reply was not usable JSON) | validate (SQL failed validation)
SQL_VALIDATION_FAILURES = Counter(
    "nq_sql_validation_failures_total",
    "Candidate SQL rejected before reaching the user.",
    ["kind"],
)
REPAIR_ITERATIONS = Histogram(
    "nq_repair_iterations",
    "Repair rounds needed per /generate (0 = first answer was valid).",
    ["result"],  # success | failed
    buckets=(0, 1, 2, 3, 5),
)

CACHE_LOOKUPS = Counter("nq_cache_lookups_total", "Result-cache lookups.", ["result"])  # hit|miss


class MetricsMiddleware:
    """Pure ASGI middleware (not BaseHTTPMiddleware) so timing is cheap and exact."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == "/metrics":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status = 500  # if the app raises before responding, that is what the client sees

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            # The router stores the matched route in the scope; use its template
            # ("/items/{id}") so cardinality stays bounded. Unmatched -> 404 bucket.
            route = getattr(scope.get("route"), "path", "unmatched")
            labels = (scope["method"], route, str(status))
            HTTP_REQUESTS.labels(*labels).inc()
            HTTP_LATENCY.labels(*labels).observe(time.perf_counter() - start)


def metrics_endpoint(_: Request) -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
