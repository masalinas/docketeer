# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS builder-api

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.6.6 /uv /uvx /bin/

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra embed --extra rerank --no-install-project

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
RUN uv sync --frozen --no-dev --extra embed --extra rerank

FROM python:3.12-slim AS api

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    FASTEMBED_CACHE_PATH=/cache/fastembed \
    FLASHRANK_CACHE_DIR=/cache/flashrank

RUN groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid 1000 --shell /usr/sbin/nologin --create-home appuser \
    && mkdir -p /cache/fastembed /cache/flashrank \
    && chown -R appuser:appuser /cache/fastembed /cache/flashrank

WORKDIR /app

COPY --from=builder-api --chown=appuser:appuser /app /app

USER appuser

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]

FROM builder-api AS builder-worker-parse

ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN uv sync --frozen --no-dev --extra parse --extra-index-url "${TORCH_INDEX_URL}"

FROM python:3.12-slim AS worker-parse

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    #DOCLING_ARTIFACTS_PATH=/cache/docling/artifacts \
    HF_HOME=/cache/docling/hf \
    XDG_CACHE_HOME=/cache/docling/xdg

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid 1000 --shell /usr/sbin/nologin --create-home appuser \
    #&& mkdir -p /cache/docling/hf /cache/docling/artifacts \
    && mkdir -p /cache/docling/hf /cache/docling/xdg\
    && chown -R appuser:appuser /cache/docling

WORKDIR /app

COPY --from=builder-worker-parse --chown=appuser:appuser /app /app

USER appuser

CMD ["python", "-m", "app.workers.parse_main"]

FROM builder-api AS builder-worker-embed

RUN uv sync --frozen --no-dev --extra embed

FROM python:3.12-slim AS worker-embed

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    FASTEMBED_CACHE_PATH=/cache/fastembed

RUN groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid 1000 --shell /usr/sbin/nologin --create-home appuser \
    && mkdir -p /cache/fastembed \
    && chown -R appuser:appuser /cache/fastembed

WORKDIR /app

COPY --from=builder-worker-embed --chown=appuser:appuser /app /app

USER appuser

CMD ["python", "-m", "app.workers.embed_main"]
