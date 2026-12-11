# Container image for the FastAPI service. Host-agnostic: works on any platform
# that runs a Dockerfile (Render, Fly.io, Railway, etc). Provide provider keys and
# other settings as environment variables at deploy time (see .env.example);
# never bake secrets into the image.
#
# Two stages: the builder has uv and resolves dependencies from the lockfile; the
# runtime stage copies only the finished virtualenv, so it ships no uv, no build
# cache and no compilers.

FROM python:3.12-slim AS builder

# Pinned uv release (not :latest) so builds are reproducible.
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first, without the project itself, so this layer is cached until
# pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Then the app, installed into the same venv.
COPY app ./app
RUN uv sync --frozen --no-dev

# The embedding model for vector retrieval, baked in so a cold start downloads
# nothing (about 130 MB). Only loaded if a request asks for vector or hybrid.
RUN .venv/bin/python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/app/models')"


FROM python:3.12-slim AS runtime

# Unprivileged user: a compromised process cannot write to the image or run as root.
RUN useradd --create-home --uid 10001 app

WORKDIR /app
COPY --from=builder --chown=app:app /app /app

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    EMBEDDING_CACHE_DIR=/app/models HF_HUB_OFFLINE=1

USER app
EXPOSE 8000

# Python (already in the image) probes /health, honouring $PORT; no curl needed.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=2)"

# Respect $PORT when the host injects one (shell form expands the variable).
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}
