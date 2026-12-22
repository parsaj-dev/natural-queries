"""FastAPI application entry point.

Wires up the app, middleware (request logging, rate limiting, CORS), and the
routes: health, provider catalog, SQL generation, and Story mode.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError

from app.config import get_settings
from app.metrics import MetricsMiddleware, metrics_endpoint
from app.observability import RateLimitMiddleware, RequestContextMiddleware, setup_logging
from app.pipeline import GenerationFailedError, GenerationOutput, generate_sql, generate_sql_events
from app.providers import AllProvidersFailedError, ModelInfo, list_models
from app.providers.base import close_client
from app.providers.catalog import default_model_id
from app.providers.discovery import refresh_forever
from app.queue import keys, producer
from app.queue.broker import QueueUnavailable
from app.queue.client import close_queue, get_publisher, get_redis, queue_configured
from app.ratelimit import RateLimiter
from app.retrieval import get_retriever, get_schema_index
from app.story import (
    ALLOWED_ELEMENTS,
    ALLOWED_SKILLS,
    Difficulty,
    MultiChapterStory,
    Story,
    StoryGenerationError,
    generate_story,
)
from app.tracing import setup_tracing

settings = get_settings()
setup_logging(settings.log_level)
logger = logging.getLogger("app")


def story_queue_mode() -> str:
    """Where Story jobs are processed: "off", "embedded" (this process) or "external"."""
    current = get_settings()
    if not queue_configured(current):
        return "off"
    return "embedded" if current.story_worker_embedded else "external"


def warm_retrieval() -> None:
    try:
        index = get_schema_index()
        index.ensure_synced()
        index.embedder.embed_query("warm up")
    except Exception:
        logger.warning("retrieval warm-up failed; the first request will retry", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker_task: asyncio.Task | None = None
    if story_queue_mode() == "embedded":
        # Imported here so an API without the queue never loads the worker.
        from app.queue.worker import run_embedded

        worker_task = asyncio.create_task(run_embedded(), name="story-worker")
    # Keep the model list current without holding up startup.
    refresh_task = asyncio.create_task(refresh_forever(), name="model-refresh")
    if settings.retrieval_mode in ("vector", "hybrid"):
        # Load the embedding model and check the stored embeddings in the
        # background, so the first question after a cold start does not wait.
        asyncio.get_running_loop().run_in_executor(None, warm_retrieval)
    yield
    refresh_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await refresh_task
    if worker_task is not None:
        # A job cut off here stays unacked and is recovered after the visibility timeout.
        worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker_task
    # Release the pooled HTTP connections to the providers on shutdown.
    await close_client()
    await close_queue()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

# The expensive endpoints worth protecting from abuse.
_RATE_LIMITED_PATHS = {"/generate", "/generate/stream", "/story", "/story/jobs"}

# Middleware runs outermost-first in reverse order of registration, so add the
# rate limiter first (innermost), then request logging, then CORS last so it is
# outermost and sets CORS headers on every response, including 429s and errors.
if settings.rate_limit_per_minute > 0:
    app.add_middleware(
        RateLimitMiddleware,
        limiter=RateLimiter(settings.rate_limit_per_minute),
        protected_paths=_RATE_LIMITED_PATHS,
    )
app.add_middleware(RequestContextMiddleware)
app.add_middleware(MetricsMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.add_route("/metrics", metrics_endpoint, include_in_schema=False)
setup_tracing(app)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe used by the frontend and deploy platform."""
    return {
        "status": "ok",
        "environment": settings.environment,
        "story_queue": story_queue_mode(),
    }


class ProvidersResponse(BaseModel):
    models: list[ModelInfo]
    default: str


@app.get("/providers")
def providers() -> ProvidersResponse:
    """List the selectable models and which one is the default.

    The frontend uses this to build its model picker; ``byok_only`` models
    prompt the user for a key.
    """
    return ProvidersResponse(
        models=list_models(), default=default_model_id(get_settings().default_model)
    )


class GenerateRequest(BaseModel):
    # populate_by_name lets the frontend send apiKey (its convention) while the
    # field stays snake_case here. protected_namespaces silences the warning
    # about a field literally named "model".
    model_config = ConfigDict(populate_by_name=True, protected_namespaces=())

    question: str
    model: str | None = None
    api_key: str | None = Field(default=None, alias="apiKey")
    # Schema retrieval for this request; unset uses RETRIEVAL_MODE. Lets the eval
    # score every mode against one deployment.
    retrieval: Literal["whole", "keyword", "vector", "hybrid"] | None = None


def _validate_generate_request(request: GenerateRequest) -> str:
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="question must not be empty")
    if len(question) > settings.max_question_chars:
        raise HTTPException(
            status_code=422,
            detail=f"question is too long (max {settings.max_question_chars} characters)",
        )
    return question


@app.post("/generate")
async def generate(request: GenerateRequest) -> GenerationOutput:
    """Turn an English question into validated, runnable DuckDB SQL.

    The SQL is validated server-side but executed in the browser. A 422 means we
    could not produce valid SQL; a 502 means every provider was unreachable.
    """
    question = _validate_generate_request(request)

    try:
        return await generate_sql(
            question,
            model=request.model,
            api_key=request.api_key,
            max_tokens=settings.max_output_tokens,
            use_cache=settings.cache_enabled,
            retriever=get_retriever(request.retrieval or settings.retrieval_mode),
        )
    except GenerationFailedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AllProvidersFailedError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _sse_message(event_type: str, data: dict[str, object]) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


@app.post("/generate/stream", response_class=StreamingResponse)
async def generate_stream(request: GenerateRequest) -> StreamingResponse:
    """Stream SQL generation progress and the final result as SSE."""
    question = _validate_generate_request(request)

    async def stream() -> AsyncIterator[str]:
        try:
            async for event in generate_sql_events(
                question,
                model=request.model,
                api_key=request.api_key,
                max_tokens=settings.max_output_tokens,
                use_cache=settings.cache_enabled,
                retriever=get_retriever(request.retrieval or settings.retrieval_mode),
            ):
                yield _sse_message(str(event["type"]), event)
        except GenerationFailedError as exc:
            yield _sse_message("error", {"status": 422, "detail": str(exc)})
        except AllProvidersFailedError as exc:
            yield _sse_message("error", {"status": 502, "detail": str(exc)})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class StoryRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, protected_namespaces=())

    mode: Literal["single", "multi"] = "single"
    elements: list[str]
    skills: list[str]
    difficulty: Difficulty = "beginner"
    model: str | None = None
    api_key: str | None = Field(default=None, alias="apiKey")


def _validate_story_request(request: StoryRequest) -> None:
    """Shared by /story and /story/jobs so both reject the same bad input."""
    if not request.elements or not request.skills:
        raise HTTPException(status_code=422, detail="select at least one element and one skill")
    unknown = (set(request.elements) - ALLOWED_ELEMENTS) | (set(request.skills) - ALLOWED_SKILLS)
    if unknown:
        raise HTTPException(
            status_code=422, detail=f"unknown elements or skills: {', '.join(sorted(unknown))}"
        )


@app.post("/story")
async def story(request: StoryRequest) -> Story | MultiChapterStory:
    """Generate a Story-mode lesson whose solutions are validated, runnable SQL.

    Returns a single adventure or a multi-chapter saga depending on ``mode``.
    """
    _validate_story_request(request)

    try:
        return await generate_story(
            request.mode,
            request.elements,
            request.skills,
            request.difficulty,
            model=request.model,
            api_key=request.api_key,
            use_cache=settings.cache_enabled,
        )
    except StoryGenerationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AllProvidersFailedError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


class JobAccepted(BaseModel):
    job_id: str
    status: str


@app.post("/story/jobs", status_code=202)
async def enqueue_story_job(
    request: StoryRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, max_length=200),
) -> JobAccepted:
    """Queue a Story generation for the worker and return at once (poll the job).

    Same body as /story. A duplicate (same Idempotency-Key, or same lesson when
    none is given) returns the existing job instead of a second one.
    """
    _validate_story_request(request)
    if request.api_key is not None:
        # Anything queued sits in Redis; a user's secret must never go there.
        raise HTTPException(
            status_code=422,
            detail=(
                "bring-your-own-key models use the synchronous /story endpoint; "
                "keys are never stored in the queue"
            ),
        )
    r = get_redis()
    if r is None:
        raise HTTPException(status_code=503, detail="job queue is not configured")

    payload = {
        "mode": request.mode,
        "elements": request.elements,
        "skills": request.skills,
        "difficulty": request.difficulty,
        "model": request.model,
    }
    try:
        job_id, created = await producer.enqueue(
            r, payload, idempotency_key, settings.story_job_ttl_seconds, get_publisher()
        )
        # A duplicate may already be running or done; report where it really is.
        status = "queued" if created else await r.hget(keys.job_key(job_id), "status")
    except (RedisError, QueueUnavailable) as exc:
        raise HTTPException(status_code=503, detail="job queue is unavailable") from exc
    response.headers["Location"] = f"/story/jobs/{job_id}"
    return JobAccepted(job_id=job_id, status=status or "queued")


class JobStatus(BaseModel):
    job_id: str
    status: str
    attempts: int
    created_at: str | None
    started_at: str | None
    finished_at: str | None
    error: str | None
    result: Story | MultiChapterStory | None


def _iso(epoch: str | None) -> str | None:
    return datetime.fromtimestamp(float(epoch), UTC).isoformat() if epoch else None


@app.get("/story/jobs/{job_id}")
async def story_job(job_id: str) -> JobStatus:
    """Current state of a queued Story job; ``result`` is set once it succeeded."""
    r = get_redis()
    if r is None:
        raise HTTPException(status_code=503, detail="job queue is not configured")
    try:
        job = await producer.get_job(r, job_id)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="job queue is unavailable") from exc
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")

    result = json.loads(job["result"]) if job.get("result") else None
    return JobStatus(
        job_id=job_id,
        status=job["status"],
        attempts=int(job.get("attempts") or 0),
        created_at=_iso(job.get("created_at")),
        started_at=_iso(job.get("started_at")),
        finished_at=_iso(job.get("finished_at")),
        error=job.get("error") or None,
        result=result,
    )
