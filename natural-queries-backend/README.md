# Natural Queries Backend

FastAPI service that turns plain-English questions into validated SQL over the
Alberta groundwater schema. The data itself is never queried here: the browser
runs the SQL against Parquet via DuckDB-WASM. This service only generates SQL.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) for dependency and environment management

## Setup

```bash
cd natural-queries-backend
uv sync                       # create .venv and install deps (incl. dev tools)
cp .env.example .env          # then fill in values as needed
```

## Running

```bash
uv run uvicorn app.main:app --reload --port 8000
```

Then check the health endpoint:

```bash
curl http://localhost:8000/health
# {"status":"ok","environment":"development"}
```

## Configuration

Settings load from the environment (or a local `.env`, which is gitignored) via
`app/config.py`. See `.env.example` for the full list.

| Variable | Purpose | Default |
|---|---|---|
| `ENVIRONMENT` | Label surfaced by `/health` | `development` |
| `CORS_ORIGINS` | Comma-separated browser origins allowed to call the API | prod site + `localhost:5173` |
| `GOOGLE_API_KEY` | Google AI Studio key (Gemini) | empty |
| `GROQ_API_KEY` | Groq key | empty |
| `ANTHROPIC_API_KEY` | Anthropic key (normally empty: Claude is BYO-key) | empty |
| `DEFAULT_MODEL` | Override for the model used when a request names none. Ignored once the id is gone | empty: chosen by rule |
| `FALLBACK_MODELS` | Override for the models tried when the chosen one errors | empty: built by rule |
| `MODEL_REFRESH_HOURS` | How often the model list is rebuilt from the providers' live lists (`app/providers/discovery.py`). 0 keeps the built-in list | `24` |
| `MAX_OUTPUT_TOKENS` | Cap on output tokens per generation | `2048` |
| `CACHE_ENABLED` | Cache identical requests in memory | `true` |
| `RATE_LIMIT_PER_MINUTE` | Per-IP requests/min for `/generate`, `/generate/stream`, `/story`, and `/story/jobs` (0 disables) | `30` |
| `LOG_LEVEL` | App log verbosity | `INFO` |

## Providers and models

The backend can call three providers behind one interface
(`app/providers/`): Google AI Studio (Gemini), Groq, and Anthropic (Claude).
`GET /providers` lists the selectable models for the frontend's picker.

Keys are server-held by default. A request may carry its own key (bring your own
key), which is used only for the model that request explicitly chooses;
fallbacks always use server keys. Claude is BYO-key only here, so it has no
server key and the schema prompt is cached on Anthropic's side to cut cost.

To add, remove, or correct a model (including fixing an API model id), edit
`app/providers/catalog.py`. Defaults and selection rationale are in
`ROADMAP.md`, Phase 3b.

### Schema retrieval (RAG)

Which tables go into the `/generate` prompt. `RETRIEVAL_MODE` sets the default
and a request may choose its own with `"retrieval"`:

| Mode | How it picks tables |
| --- | --- |
| `whole` | All 17 tables (about 3K tokens). The default. |
| `keyword` | Word overlap between the question and each table's name, description and columns. |
| `vector` | Each table's description embedded with `BAAI/bge-small-en-v1.5` (fastembed, ONNX, in-process, no API) and stored in **pgvector** on a free Neon Postgres. The question is embedded the same way and the nearest `VECTOR_TOP_K` tables are taken by cosine distance (`<=>`). |
| `hybrid` | The keyword and vector rankings merged by reciprocal rank fusion, top `HYBRID_TOP_K`. |

Every mode but `whole` adds the tables one foreign-key hop away so joins keep
their partner table, and `vector` and `hybrid` fall back to the whole schema if
the database or the model fails. The embeddings sync on first use: a table
whose description changed is embedded again, one whose description did not is
left alone (`schema_embeddings`, keyed by table and model, with a content hash).
With `DATABASE_URL` unset they are kept in memory instead.

How the four compare on the 70-question eval is in
[evals/RETRIEVAL.md](evals/RETRIEVAL.md). The model is baked into the Docker
image; loaded, it adds about 230 MB, and the API stays near 355 MB resident,
inside a 512 MB free instance, because it embeds one text at a time on one
thread.

## Hardening

- **Caching:** identical `/generate` and `/generate/stream` questions (whitespace/case-normalized) and
  identical `/story` selections are served from an in-memory LRU cache, so repeats
  are instant and free. Per process; a shared cache would be needed across instances.
- **Rate limiting:** `/generate`, `/generate/stream`, `/story`, and `/story/jobs` are limited per client IP
  (`RATE_LIMIT_PER_MINUTE`). Over the limit returns `429` with `Retry-After`.
- **Observability:** every request gets a short id, returned as `X-Request-ID` and
  logged as one JSON line with method, path, status, duration, and client.
- **Cost caps:** output tokens are bounded by `MAX_OUTPUT_TOKENS`.

## Streaming SQL generation

`POST /generate/stream` accepts the same JSON body as `POST /generate` and sends
server-sent events (`text/event-stream`). Each message has an `event:` line and
a `data:` line with a JSON payload, followed by a blank line.

- `cached` precedes `result` on a cache hit.
- `retrieval` reports the retrieval mode, selected table count, and elapsed milliseconds.
- `draft_started` marks the start of an attempt. `draft` reports the responding
  model, provider, and elapsed milliseconds.
- `check` reports each evaluated check in order (`json`, `parse`, `read_only`,
  `bind`) with its pass or fail status and any error. Checks stop at the first failure.
- `repair` carries the feedback for an attempt that will be retried.
- `result` carries the same generation output as `/generate` in `data.output`.
- `error` ends the stream with `status` and `detail`. Status `422` means the retry
  budget was exhausted, and `502` means all providers failed.

Invalid requests return a regular HTTP `422` before streaming starts.

## Lesson job queue

Lesson generation can take a minute or more (several LLM calls plus a repair
loop), so it can also run off the request path. `POST /story` is unchanged and
stays synchronous; the queue is an additional path that needs Redis
(`REDIS_URL`) and a worker. With `REDIS_URL` empty the job endpoints answer
`503 {"detail": "job queue is not configured"}` and the Learn page falls back to
`/story`.

**In the live app.** The Learn page queues every lesson written with a server
key and polls the job. Bring-your-own-key lessons still call `/story`, because
a user's key must never be stored in Redis. The live API has one free web
service and no worker service, so the worker loop runs inside the API process
(`STORY_WORKER_EMBEDDED=true`) against a free Upstash Redis. `/health` reports
which form is running as `story_queue`: `off`, `embedded` or `external`.

Two things follow from the free tiers, and both are deliberate:

- The free Redis counts commands per month, so the embedded loop blocks on the
  stream for `STORY_WORKER_IDLE_BLOCK_SECONDS` (30) when idle, wakes early only
  when a retry is due, and refreshes the queue gauges only after it did work.
  An idle loop costs four commands per wake-up.
- The free web service is stopped when idle and on every deploy. A lesson cut
  off that way stays unacked in the stream's pending list and is claimed again
  after the visibility timeout, the same recovery as a killed worker.

| Endpoint | Purpose |
|----------|---------|
| `POST /story/jobs` | Same body as `/story`. Returns `202 {"job_id", "status": "queued"}` and a `Location: /story/jobs/{id}` header. Optional `Idempotency-Key` header. |
| `GET /story/jobs/{id}` | `{"job_id", "status", "attempts", "created_at", "started_at", "finished_at", "error", "result"}`. `404` if unknown. `result` is the story once `status` is `succeeded`. |

A body with `apiKey` is rejected with 422: bring-your-own-key requests must use
the synchronous `/story`, because nothing a user supplies as a secret is ever
written to Redis. Without an `Idempotency-Key`, the dedupe key is derived from
the story cache key, so the same lesson requested twice within
`STORY_JOB_TTL_SECONDS` returns the same job. Once that job is `dead`, asking
again starts a new one.

Run the worker as its own process with `python -m app.queue.worker` (the
Compose stack and the Helm chart do), or inside the API with
`STORY_WORKER_EMBEDDED=true`. It serves Prometheus metrics
(and acts as its own health check) on `WORKER_METRICS_PORT` (default 9100) and
shuts down cleanly on SIGTERM.

**Why Redis Streams.** A consumer group plus the pending entries list gives
at-least-once delivery and crash recovery natively: a message stays pending
until it is acked, and `XAUTOCLAIM` hands it to another worker after the
visibility timeout. Redis was a gap we wanted in the stack anyway, and it is one
less broker than RabbitMQ. RQ and arq would work, but they hide the retry and
dead-letter mechanics that are the point of this exercise, so here they are
explicit and testable.

**Job lifecycle.** `queued` (API wrote the job hash and appended to the stream)
-> `running` (a worker took the per-job lock) -> `succeeded`, or `retrying` (a
failed attempt waiting in the delayed set) -> `running` again, or finally
`dead`. The job hash `nq:story:job:{id}` is the source of truth; stream messages
only carry the job id and the W3C trace context, so the worker's span is a child
of the API request that enqueued the job.

**Retries and the DLQ.**

- Any failure of an attempt is retried: all providers failing, timeouts,
  connection errors, `StoryGenerationError` (no valid SQL after the model's own
  repair loop), or an unexpected exception.
- Each failure adds 1 to `attempts`. Below `STORY_JOB_MAX_ATTEMPTS` (default 4)
  the job goes into the `nq:story:delayed` sorted set, scored by its ready time,
  with delay `base * 2**(attempt-1)` plus a little jitter, capped at 60s
  (`STORY_JOB_BACKOFF_BASE_SECONDS`, default 2). A Lua script moves due jobs
  back onto the stream atomically, so only one worker moves each.
- At the limit the job becomes `dead` and an entry goes to the `nq:story:dlq`
  stream with the reason `max_attempts`.
- A malformed message (unknown or missing job id, unparseable request) can never
  succeed, so it is dead-lettered at once with reason `malformed`.
- Crash recovery: if a worker dies mid-job, its message stays pending. After
  `STORY_JOB_VISIBILITY_TIMEOUT_SECONDS` (default 60; keep it above a normal job,
  though a live worker keeps its job alive with a heartbeat) another worker
  claims it. A job found still `running` on redelivery counts the crash as an
  attempt, so a job that keeps killing workers ends in the DLQ too.
- Delivery is at-least-once: a finished job redelivered is acked without
  running again, and a per-job lock stops two workers running the same job.

### Kafka as the other backend

`STORY_QUEUE_BACKEND=kafka` moves delivery to a Kafka-compatible broker. Redis
Streams is the default and is what the live app runs. The Kafka backend is tested
against Kafka in CI and is not deployed anywhere.

The worker talks to a small interface (`app/queue/broker.py`: receive, ack, retry,
dead-letter). Job records, dedupe keys and per-job locks stay in Redis with both
backends, because Kafka is a log and cannot look a job up by id. So the Kafka setup
needs Redis too.

| | Redis Streams | Kafka |
|---|---|---|
| Ack | Per message (`XACK`) | One committed offset per partition. A worker holds one message at a time and never commits past an unfinished one |
| Worker dies mid-job | The message idles in the pending list and is claimed after the visibility timeout | The group drops the worker after the session timeout (same setting, at least 6 s) and the next owner starts at the committed offset |
| Parallel workers | Any number | At most one per partition (`KAFKA_PARTITIONS`, 3) |
| Order | One queue, first in first out | Only within a partition |
| A slow or locked job | Other jobs go around it | Jobs behind it in its partition wait, even if another worker is idle |
| Delayed retry | Sorted set by due time, moved back by a script | A retry topic per backoff step with a not-before header; the partition is paused until then |
| Retry scheduled twice after a crash | Collapses to one entry | Two messages; the lock and the job status stop a second run once the job is finished, but the copy can use up an attempt early |
| Enqueue | Record and message in one Redis | Two systems. If the publish fails, the job is marked `dead`, so asking again starts a new one |
| Dead letters | `nq:story:dlq` stream | `nq.story.dlq` topic, kept forever |

Both are at-least-once. Kafka transactions would not make it exactly-once: the lesson
is written by an outside API and the result is stored in Redis, neither of which a
Kafka transaction covers. In both, a retry is never early but can be late. On Kafka
the fourth and later backoffs share a topic, so one can wait behind a longer one
(up to the 60 s cap).

`tests/test_queue_contract.py` runs the same retry, dead-letter, duplicate and crash
tests on both, including one that kills a real worker process mid-job with SIGKILL. In
CI they run against Redis plus a real broker, once on Redpanda and once on Apache Kafka.
The file's header has the commands to run them locally. The client is `aiokafka`, an
optional extra (`uv sync --extra kafka`) that the deployed image does not install.

### Inspecting the DLQ

```bash
redis-cli XLEN nq:story:dlq
redis-cli XRANGE nq:story:dlq - + COUNT 10        # job_id, reason, error, trace context
redis-cli HGETALL nq:story:job:<job_id>            # status, attempts, error, request
redis-cli XINFO GROUPS nq:story:jobs               # lag and pending per group
redis-cli XPENDING nq:story:jobs nq-story-workers  # delivered, unacked messages
redis-cli ZRANGE nq:story:delayed 0 -1 WITHSCORES  # jobs waiting out a backoff
```

To retry a dead job after fixing the cause, set its `attempts` to 0 and `status`
to `queued` (`HSET`), then `XADD nq:story:jobs '*' job_id <job_id>`.

The local stack (`observability/`) runs Redis and a worker with short timeouts.
`POST /mode {"mode": "fail"}` on the mock LLM (inside the compose network,
`http://mock-llm:9000`) drives retries and the DLQ, and `{"mode": "slow"}` gives
a 20s window to kill the worker and watch another one recover the job.
`observability/queue-demo.sh` runs all of it; the recorded run, with the Grafana
panels, the DLQ alert firing and a trace from API to worker, is in
[`docs/queue-evidence.md`](../docs/queue-evidence.md).

## Deploying

The service is packaged as a `Dockerfile` and runs on any container host
(Fly.io, Render, Railway). It is self-contained: the schema ships inside the
`app` package, so the image does not need the `etl/` tree or the raw data.

```bash
docker build -t natural-queries-api .
docker run -p 8000:8000 --env-file .env natural-queries-api
```

Provide settings as environment variables at deploy time (see `.env.example`);
never bake secrets into the image. The container respects `$PORT` if the host
injects one. After deploying, point the frontend's `VITE_API_URL` at the URL and
set `CORS_ORIGINS` to include the site origin.

`backend-ci.yml` runs ruff and the test suite on every backend change. The tests
are fully offline (providers are mocked), so CI needs no API keys.

## Development

```bash
uv run ruff check .           # lint
uv run ruff format .          # format
uv run pytest                 # tests
```

## Layout

```
app/
  main.py      FastAPI app, CORS, routes (/health, /providers)
  config.py    settings loaded from env via pydantic-settings
  schema/      typed schema metadata + prompt rendering
  providers/   LLM adapters (google, groq, anthropic), catalog, router
  retrieval/   choose which tables go in the prompt (whole, keyword, vector, hybrid)
  pipeline/    generate -> validate -> repair loop and SQL validation
  story/       Learn page lesson generation, validation, and caching
  queue/       job queue: enqueue helpers, the worker, Redis and Kafka brokers
tests/         pytest suite
etl/           Access-to-Parquet build (see etl/README.md)
```

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness probe. |
| `GET /providers` | List selectable models and the default for the picker. |
| `POST /generate` | Turn a question into validated SQL plus an explanation. |
| `POST /generate/stream` | Stream SQL generation progress and the result. |
| `POST /story` | Generate a lesson for the Learn page (single or multi-chapter). |
| `POST /story/jobs`, `GET /story/jobs/{id}` | Queue a lesson generation and poll it (needs Redis; see "Lesson job queue"). |

`POST /generate` request:

```json
{ "question": "show me the wells with the highest iron content",
  "model": "openai/gpt-oss-120b",   // optional, defaults to DEFAULT_MODEL
  "apiKey": "..." }                  // optional, bring-your-own key for that model
```

Response:

```json
{ "sql": "SELECT ...",
  "explanation": { "reasoning": [...], "sqlBreakdown": [{"part": "...", "explanation": "..."}], "concepts": [...] },
  "model": "openai/gpt-oss-120b", "provider": "groq", "attempts": 1,
  "cached": false, "timings_ms": { "retrieval": 0.5, "llm": 420.0, "validate": 18.0, "total": 439.0 } }
```

The SQL is validated server-side (parsed, checked read-only, every table/column
confirmed against the schema via a DuckDB bind-check) but executed in the
browser. A `422` means no valid SQL could be produced within the retry budget; a
`502` means every provider was unreachable.

`timings_ms` reports retrieval time, total provider time, total validation time,
and overall generation time. Cache hits set `cached` to `true` and retain the
original generation timings.

`POST /story` takes `{ mode: "single" | "multi", elements, skills, difficulty,
model?, apiKey? }` and returns a lesson whose every step `solution` is validated
the same way (and repaired if needed), so the browser can execute it to grade
the student. Generated lessons are cached in memory by their selection, so the
same request returns the same lesson quickly.
