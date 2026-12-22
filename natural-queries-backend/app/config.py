"""Application settings, loaded from the environment via pydantic-settings.

Every value here can be overridden with an environment variable (or a local .env
file, which is gitignored). See .env.example for the full list and defaults.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Service metadata
    app_name: str = "Natural Queries API"
    environment: str = "development"

    # Comma-separated list of origins allowed to call the API from a browser.
    # Defaults cover the production site and the local Vite dev server.
    cors_origins: str = Field(
        default="https://naturalqueries.parsaj.dev,http://localhost:5173",
    )

    # Provider API keys. Optional at this stage; the pipeline that uses them
    # arrives in Phase 3. Keys are read here so they live in one place and never
    # get hardcoded. Leave blank to rely on bring-your-own-key requests.
    google_api_key: str = ""
    groq_api_key: str = ""
    anthropic_api_key: str = ""

    # Model used when a request does not name one. Empty (the default) lets the
    # catalog choose by rule; a value is used only while it names a server-keyed
    # model the catalog still has (app/providers/catalog.py).
    default_model: str = ""

    # Ordered fallbacks tried when the chosen model errors out. Comma-separated
    # catalog ids. Empty lets the catalog build the chain by rule.
    fallback_models: str = ""

    # Ask each provider for its live model list at startup and again after this
    # many hours. 0 keeps the built-in list.
    model_refresh_hours: float = 24.0

    # Cap on output tokens per generation, to bound cost and latency.
    max_output_tokens: int = 2048

    # Reject questions longer than this many characters (bounds prompt size/cost).
    max_question_chars: int = 1000

    # How much schema to put in the generation prompt: "whole" (the full schema),
    # "keyword" (word overlap), "vector" (embedding search in pgvector) or
    # "hybrid" (keyword and vector rankings fused). A request may pick its own.
    # Hybrid is the default because it matched the whole schema on the eval
    # (70 of 70) with the smallest prompt; see evals/RETRIEVAL.md. It falls back
    # to the whole schema if the database or the model fails.
    retrieval_mode: str = "hybrid"

    # Tables the vector and hybrid retrievers keep before adding foreign-key
    # neighbours. Chosen on the eval's dev split only (evals/retrieval.py).
    vector_top_k: int = 5
    hybrid_top_k: int = 3

    # Postgres with pgvector for the schema embeddings. Empty keeps them in memory.
    database_url: str = ""

    # fastembed model for the vector retrievers, and where its files are cached
    # (the Docker image bakes them in so a cold start downloads nothing).
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: str = ""

    # Cache identical requests (same question/selection and model) so repeats are
    # instant and free. In-memory, per process.
    cache_enabled: bool = True

    # Per-IP request budget for the expensive endpoints (/generate, /story).
    # Requests allowed per minute; 0 disables rate limiting.
    rate_limit_per_minute: int = 30

    # Redis URL for the Story job queue. Empty disables the queue: POST /story/jobs
    # answers 503 and the synchronous POST /story is unaffected.
    redis_url: str = ""

    # What carries the jobs: "redis" (Redis Streams) or "kafka" (any Kafka-compatible
    # broker; needs the "kafka" extra and KAFKA_BOOTSTRAP_SERVERS). REDIS_URL is needed
    # with both, because job records, dedupe keys and locks stay in Redis.
    story_queue_backend: Literal["redis", "kafka"] = "redis"
    kafka_bootstrap_servers: str = ""
    # Topics and the consumer group are named <prefix>.jobs, <prefix>.retry.1 and so on.
    kafka_topic_prefix: str = "nq.story"
    # Partitions per topic when the worker or API creates it. This is the most workers
    # that can run jobs at the same time.
    kafka_partitions: int = 3
    # Copies of each message. 1 suits a single local broker; a real cluster wants 3.
    kafka_replication_factor: int = 1

    # Failed attempts allowed per job before it is dead-lettered.
    story_job_max_attempts: int = 4
    # Retry delay is base * 2**(attempt-1) plus jitter, capped at 60s.
    story_job_backoff_base_seconds: float = 2.0
    # A delivered but unacked message idle this long may be claimed by another
    # worker (crash recovery). Keep it above a normal job's duration.
    story_job_visibility_timeout_seconds: int = 60
    # How long job records and idempotency keys live in Redis.
    story_job_ttl_seconds: int = 86400
    # Run the worker loop inside the API process. For hosts with one free web
    # service and no background workers; ``python -m app.queue.worker`` is the
    # separate-process form.
    story_worker_embedded: bool = False
    # How long the embedded worker blocks on the stream when idle. Every wake-up
    # costs a few Redis commands, and a free Redis counts commands per month.
    story_worker_idle_block_seconds: int = 30

    # Logging verbosity for the app logger.
    log_level: str = "INFO"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def fallback_model_list(self) -> list[str]:
        return [m.strip() for m in self.fallback_models.split(",") if m.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance so the env is parsed only once."""
    return Settings()
