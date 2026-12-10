"""OpenTelemetry tracing, enabled only when OTEL_EXPORTER_OTLP_ENDPOINT is set.

Unset, nothing is installed: no SDK provider, no instrumentation, no exporter, no
network. The ``tracer`` below then hands out no-op spans, so the manual spans in
the pipeline cost essentially nothing and the app behaves exactly as before.
"""

import os

from fastapi import FastAPI
from opentelemetry import trace

tracer = trace.get_tracer("natural_queries")


def setup_tracing(app: FastAPI) -> bool:
    """Install tracing on ``app``. Returns True if it was enabled."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False

    # Imported lazily so the disabled path never touches the SDK/exporter.
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    # Resource.create() honours OTEL_SERVICE_NAME; default it to something useful.
    service = os.environ.get("OTEL_SERVICE_NAME", "natural-queries-api")
    resource = Resource.create({"service.name": service})
    provider = TracerProvider(resource=resource)
    # The exporter reads the endpoint (and headers) from the standard OTEL_* env vars.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)

    # Server spans per request (health checks and scrapes are noise: excluded).
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics")
    # Client spans for every outbound LLM call; also propagates traceparent.
    HTTPXClientInstrumentor().instrument()
    return True
