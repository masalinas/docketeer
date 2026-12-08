# Design

## Context

See `proposal.md` (Why) for motivation and `specs/*/spec.md` for normative worker and parsing requirements.

Change 02 (`backend-ingestion-api`) established the FastAPI gateway, PostgreSQL metadata tables (`collections`, `documents`), SeaweedFS S3 `BlobStore`, Valkey/Redis `RedisStreamQueue` (`stream:parse`), and `RedisEventBus` (`events:pipeline` + `events:history`). This change implements Pool 1 (`worker-parse`) inside `docketeer-backend`, consuming `stream:parse`, running local multi-format parsing/OCR/chunking with Docling, saving reusable parsed artifacts to S3 under `parsed/{document_id}/`, and handing off jobs to `stream:embed`.

## Goals / Non-Goals

**Goals:**
- Build a reusable, horizontally scalable Redis Streams consumer-group engine (`app/workers/base.py`) that both `worker-parse` (Change 03) and `worker-embed` (Change 04) share without duplication.
- Parse all 7 contract-supported formats (`pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`) 100% locally with selective OCR routing so native digital PDFs avoid OCR overhead while scanned PDFs and images receive accurate OCR.
- Persist canonical parsed outputs (`document.md`, `document.json`, `chunks.jsonl`) in S3 so downstream embedding/model changes can re-index directly from S3 without re-running OCR.
- Keep the `api` container image slim by isolating Docling/PyTorch dependencies in a dedicated `parse` extra and `worker-parse` Docker build target.

**Non-Goals:**
- Consuming `stream:embed`, generating embeddings/BM25 vectors, or writing to Qdrant (Change 04).
- GPU-accelerated OCR/VLM profiles or Kubernetes/KEDA manifests (Changes 07–08).
- Modifying `contracts/openapi.yaml` (all statuses `parsing`, `chunking`, `embedding`, `failed` and SSE events already exist in the v1 contract).

## Decisions

### 1. Reusable Redis Streams Consumer Harness (`app/workers/base.py`)
- **Decision:** Implement a generic `StreamWorker` + `DocumentLockLease` module parameterized by `StreamWorkerConfig` (`stream_name`, `dead_letter_stream`, `group_name`, `lock_prefix`, `concurrency`, `batch_size`, `block_ms`, `claim_idle_ms`, `autoclaim_interval_seconds`, `max_attempts`, `lock_ttl_seconds`, `heartbeat_file`, `shutdown_grace_seconds`).
  - Consumer name: `{hostname}-{pid}-{uuid4().hex[:8]}` for collision-free horizontal scaling (`docker compose up --scale worker-parse=N`).
  - Startup creates consumer group idempotently (`XGROUP CREATE <stream> <group> 0 MKSTREAM`, ignoring `BUSYGROUP`).
  - `XREADGROUP` batch reading throttled via `asyncio.Semaphore(concurrency)`.
  - Per-document distributed lock (`{lock_prefix}:{document_id}`, `NX EX 30`) with a background lease-renewal loop refreshing lock TTL and resetting PEL idle time (`XCLAIM ... JUSTID min_idle_time=0`) every `min(10, autoclaim_interval)` seconds.
  - Background `XAUTOCLAIM` task reclaims orphan messages idle > `CLAIM_IDLE_MS` (default `60000` ms) from crashed peers and feeds them through the exact same processor path.
  - Pre-execution poison-pill guard: if `delivery_count > MAX_ATTEMPTS` (default `3`), mark document `failed` (`PARSER_FAILED`), append to `stream:parse:dead`, publish `failed` SSE event, and `XACK`.
  - Liveness heartbeat file (`/tmp/worker_parse_heartbeat`) updated periodically for fast zero-network container healthchecks; `SIGTERM`/`SIGINT` triggers graceful drain up to `stop_grace_period`.
- **Alternatives considered:**
  - *Celery / Dramatiq*: Adds a second broker abstraction and loses direct parity with our Redis Streams + KEDA `redis-streams` scaler architecture proven in `bwaai2`.

### 2. Hexagonal `DocumentParser` Port & Selective-OCR `DoclingParser` Adapter
- **Decision:** Define `DocumentParser` protocol (`app/ports/parser.py`) returning `ParseResult` (`page_count`, `markdown`, `document_json`, `chunks: list[ParsedChunk]`, `ocr_pages`, `parser_engine`). Implement `DoclingParser` (`app/adapters/docling_parser.py`) with two routing paths:
  - **Fast Text/Markdown Path (`.txt`, `.md`)**: Pure-Python heading-aware splitter respecting `CHUNK_MAX_TOKENS` (default `512`) and paragraph boundaries, preserving section breadcrumbs and generating `contextualized_text` (`"{filename} | {section}\n{text}"`) without loading ML models.
  - **Docling Rich/OCR Path (`.pdf`, `.docx`, `.pptx`, `.png`, `.jpg`)**: Executed off the event loop via `asyncio.to_thread` using lazy process-scoped `DocumentConverter` singletons (one with `do_ocr=False` and one with `do_ocr=True`, both with `do_table_structure=True`) plus `HybridChunker` (`docling-core`).
  - **Selective OCR Routing (`DOCLING_OCR_MODE=auto|always|never`)**: For PDFs in `auto` mode, pre-inspect pages via `pypdfium2` counting non-whitespace characters per page. Only if any page falls below `DOCLING_OCR_TEXT_THRESHOLD` (default `25` chars) is the OCR-enabled converter selected; raster images (`png`, `jpg`) always use OCR unless `never`.
  - **Empty extraction guard**: If parsing yields zero non-empty chunks, raise permanent `ParserFailedError` (`ErrorCode.PARSER_FAILED`).
- **Rationale:** On corpora where 60–80% of PDFs are native digital, selective OCR avoids expensive OCR passes and keeps memory usage reasonable on a 16GB CPU laptop while retaining full Docling layout/table/OCR fidelity for scanned documents.
- **Alternatives considered:**
  - *Always running full-page OCR on every PDF*: 5x–10x slower on CPU and degrades native digital text accuracy.
  - *`pypdf` only*: Breaks multi-column layouts, drops tables, and fails completely on scanned PDFs/DOCX/PPTX/images.

### 3. Canonical S3 Parsed Artifact Layout (`parsed/{document_id}/`)
- **Decision:** Add S3 key helpers in `app/core/constants.py` and persist three objects per parsed document:
  - `parsed/{document_id}/document.md` (`text/markdown`)
  - `parsed/{document_id}/document.json` (`application/json`)
  - `parsed/{document_id}/chunks.jsonl` (`application/x-ndjson`, one serialized `ParsedChunk` JSON object per line)
- **Rationale:** Decouples expensive OCR/parsing from embedding generation. Note that `DELETE /api/v1/documents/{document_id}` from Change 02 already deletes the entire `parsed/{document_id}/` prefix cleanly.

### 4. Stage Transitions, Idempotency & `stream:embed` Hand-off
- **Decision:** `ParseJobProcessor` executes the following resumable, idempotent lifecycle:
  1. Look up document in PostgreSQL: if deleted (`None`) -> `XACK`; if `status` is already in `{embedding, indexing, ready}` -> `XACK` immediately (idempotent redelivery).
  2. Acquire `DocumentLockLease` (`doc:lock:parse:{document_id}`).
  3. Update DB `status="parsing"`, `progress=0.0`, publish `document.status_changed` (`queued -> parsing`).
  4. Download raw bytes from S3 (`doc.s3_key`); missing object -> permanent `DOCUMENT_NOT_FOUND` -> fail + DLQ + `XACK`.
  5. Parse and chunk via `DocumentParser`, emitting `document.progress` events.
  6. Update DB `status="chunking"`, `page_count=result.page_count`, `progress=80.0`, publish `document.status_changed` (`parsing -> chunking`).
  7. Persist `document.md`, `document.json`, and `chunks.jsonl` to S3.
  8. Enqueue `XADD stream:embed` with `{document_id, collection_id, chunks_s3_key, chunk_count, filename}` (`QueueBackend.enqueue_embed_job`).
  9. Update DB `status="embedding"`, `chunk_count=len(chunks)`, `progress=0.0`, publish `document.status_changed` (`chunking -> embedding`), and **only then** `XACK stream:parse`.
- **Rationale:** Guaranteeing `chunks.jsonl` is written and `stream:embed` is enqueued before `XACK` ensures at-least-once hand-off with zero lost documents across crashes.

### 5. Isolated `parse` Extra & Multi-Target `Dockerfile`
- **Decision:** Declare `docling` and `docling-core` under `[project.optional-dependencies] parse` in `pyproject.toml` and split `Dockerfile` into two runtime targets (`api` without `parse` extra, `worker-parse` installing `--extra parse` with CPU PyTorch wheel index by default). Add `worker-parse` service to `docker-compose.yml` (no fixed `container_name`, no exposed ports, `stop_grace_period: 60s`, heartbeat file healthcheck) so `docker compose up --scale worker-parse=N` works out of the box.
- **Rationale:** Keeps the API container light and fast to rebuild while packaging full Docling + OCR cleanly inside `worker-parse`.

## Risks / Trade-offs

- **[Docling OCR model downloads on first startup in cold containers]** → Mitigation: Mount a named Docker volume (`docketeer_docling_cache`) to cache HuggingFace/RapidOCR artifacts across worker restarts and configure `DOCLING_ARTIFACTS_PATH`.
- **[High CPU/RAM consumption if `PARSE_WORKER_CONCURRENCY` is set too high on a 16GB laptop]** → Mitigation: Default `PARSE_WORKER_CONCURRENCY=1` in `.env.example` and `docker-compose.yml`, scaling horizontally via `--scale worker-parse=N` when more CPU/RAM is available.
- **[Duplicate `stream:embed` message if worker crashes between `XADD stream:embed` and DB update + `XACK`]** → Mitigation: Change 04 (`worker-embed`) enforces idempotency by skipping documents already `ready` and doing versioned/idempotent upserts per `document_id`.
- **[Large PDFs blocking the Python asyncio event loop]** → Mitigation: Run both `pypdfium2` inspection and Docling conversion inside `asyncio.to_thread` so the heartbeat loop, lock/PEL renewal loop, and `SIGTERM` handler remain responsive at all times.

## Migration Plan

No PostgreSQL schema migration is required — the `documents` table created in Change 02 already includes `status`, `progress`, `page_count`, `chunk_count`, `error_json`, `updated_at`, and `completed_at`.
1. Add `app/ports/parser.py`, `app/adapters/docling_parser.py`, `app/workers/`, and repository/queue extensions in `docketeer-backend`.
2. Verify fast unit/integration tests (`uv run pytest -v`) with mocked parser + real fast-path parser tests, plus `ruff` and `mypy`.
3. Verify `docker compose config` and optional live smoke test with `worker-parse` container.
