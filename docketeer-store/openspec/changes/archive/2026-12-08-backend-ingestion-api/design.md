# Design

## Context

See `proposal.md` (Why) for motivation, `contracts/openapi.yaml` (in `docketeer-store`) for the authoritative HTTP contract, and `specs/*/spec.md` for normative runtime requirements.

`docketeer-backend` (`/home/miguel/git/docketeer/docketeer-backend`) is currently an empty greenfield repository. This change bootstraps the Python 3.12 (`uv`) FastAPI ingestion gateway and its backing persistence/broker adapters (`PostgreSQL 16`, `SeaweedFS` S3, `Valkey/Redis 7`) while keeping `docketeer-store` strictly free of application code.

## Goals / Non-Goals

**Goals:**
- Deliver a clean, async, horizontally stateless FastAPI ingestion API with 100% OpenAPI contract parity against `contracts/openapi.yaml`.
- Establish Hexagonal Ports & Adapters (`BlobStore`, `MetadataStore`, `QueueBackend`, `EventBus`, `VectorCleanupPort`) and shared Redis Stream constants so Changes 03 (`worker-parse-docling`), 04 (`worker-embed-qdrant`), and 05 (`rag-retrieval-api`) plug in without refactoring.
- Keep the local `docker-compose.yml` lightweight enough for a 16GB CPU development laptop while remaining directly portable to AWS RDS, ElastiCache Valkey, and Amazon S3.

**Non-Goals:**
- Implementing `worker-parse` (Docling/OCR) or `worker-embed` (Ollama/Qdrant indexing) daemons.
- Implementing retrieval, reranking, or LLM generation behind `POST /api/v1/query` (stubbed to `503 MODEL_UNAVAILABLE` for contract parity).
- Implementing authentication/RBAC (deferred past v1; `collection_id` provides logical isolation).

## Decisions

### 1. Backend Package Layout (`docketeer-backend`)
- **Decision:** Use a flat root layout under `docketeer-backend`:
  - `app/api/v1/` (`collections.py`, `documents.py`, `events.py`, `query.py`, `health.py`, `router.py`)
  - `app/core/` (`config.py`, `constants.py`, `exceptions.py`, `logging.py`, `contract.py`)
  - `app/models/` (`common.py`, `collections.py`, `documents.py`, `events.py`, `query.py`, `health.py`)
  - `app/ports/` (`blob_store.py`, `queue.py`, `event_bus.py`, `vector_cleanup.py`)
  - `app/adapters/` (`s3_blob_store.py`, `redis_queue.py`, `redis_event_bus.py`, `qdrant_cleanup.py`)
  - `app/db/` (`session.py`, `models.py`, `repositories.py`)
  - `app/services/` (`validation.py`, `ingestion.py`, `health.py`)
  - `app/main.py` (FastAPI app factory + async lifespan managing DB engine, Redis pool, S3 client config, and bucket initialization)
  - `alembic/`, `tests/`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `.env.example`, `README.md`
- **Rationale:** Clean separation between HTTP layer, domain services, and interchangeable infrastructure adapters (`SeaweedFS -> AWS S3`, `Valkey -> ElastiCache/SQS`, `Postgres -> RDS`).

### 2. PostgreSQL Schema & Race-Safe SHA-256 Deduplication
- **Decision:** Model two initial tables managed via Alembic:
  - `collections`: `collection_id VARCHAR(63) PRIMARY KEY`, `name VARCHAR(100) NOT NULL`, `description VARCHAR(500)`, `created_at TIMESTAMPTZ NOT NULL`. Initial migration seeds `collection_id='default'`, `name='Default'`.
  - `documents`: `id UUID PRIMARY KEY`, `collection_id VARCHAR(63) NOT NULL REFERENCES collections(collection_id)`, `filename VARCHAR(255) NOT NULL`, `content_type VARCHAR(128) NOT NULL`, `file_size_bytes BIGINT NOT NULL`, `sha256 CHAR(64) NOT NULL`, `s3_key VARCHAR(512) NOT NULL`, `status VARCHAR(32) NOT NULL`, `progress DOUBLE PRECISION`, `page_count INTEGER`, `chunk_count INTEGER`, `error_json JSONB`, `created_at TIMESTAMPTZ NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`, `completed_at TIMESTAMPTZ`.
  - Partial unique index: `uq_documents_collection_sha256_active ON documents (collection_id, sha256) WHERE status != 'failed'`.
  - Composite index: `ix_documents_created_id ON documents (created_at DESC, id DESC)` plus `ix_documents_collection_status ON documents (collection_id, status)`.
- **Rationale:** Enforces collection-scoped deduplication atomically even under concurrent duplicate uploads, while allowing clean re-upload retries after a `failed` document. Keyset pagination over `(created_at DESC, id DESC)` encoded as opaque base64 JSON avoids `OFFSET` drift at 100k+ rows.
- **Alternatives considered:**
  - *Storing metadata in Redis hashes/sorted sets (like `bwaai2`)*: Cannot support rich relational queries, atomic deduplication indexes, or multi-collection aggregates cleanly at 100k+ documents.

### 3. Upload Sequence & Compensation Safety
- **Decision:** Process `POST /api/v1/documents` in this exact order:
  1. Verify `collection_id` exists (`404 COLLECTION_NOT_FOUND`), enforce batch count <= 10 (`413 TOO_MANY_FILES`).
  2. Stream-read each file enforcing 50 MiB cap (`413 FILE_TOO_LARGE`), non-empty (`400 EMPTY_FILE`), extension + magic-byte validation (`415 INVALID_FILE_TYPE`), encrypted PDF pre-flight check via `pypdfium2` off the event loop (`asyncio.to_thread`, `400 ENCRYPTED_DOCUMENT`), and compute SHA-256 incrementally.
  3. Check active `(collection_id, sha256)` in PostgreSQL: if found, append existing `{document_id, filename, collection_id, status, deduplicated: true}` without touching S3 or Redis.
  4. For each new file: upload raw bytes to `BlobStore` at `raw/{collection_id}/{document_id}/{filename}` -> insert PostgreSQL row (if concurrent `IntegrityError` occurs on the partial unique index, delete the newly uploaded duplicate S3 key best-effort and return the existing row with `deduplicated: true`) -> enqueue `XADD stream:parse` -> publish `document.status_changed` (`previous_status: null, status: "queued"`) to `EventBus`.
- **Rationale:** Guarantees a worker never dequeues a job whose blob or metadata row is missing, and avoids leaking orphaned S3 objects on write collisions or failures.

### 4. Pure-Python + `pypdfium2` Magic-Byte & OOXML Validation
- **Decision:** Validate file types by combining extension allowlist (`pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`) with deterministic byte inspection:
  - `pdf`: `%PDF-` magic header + `pypdfium2.PdfDocument` load check to detect password-encrypted PDFs (`ENCRYPTED_DOCUMENT`).
  - `docx` / `pptx`: ZIP magic header (`PK\x03\x04`) + verification of `word/document.xml` (DOCX) or `ppt/presentation.xml` (PPTX) inside the archive via `zipfile`.
  - `png`: `\x89PNG\r\n\x1a\n`; `jpg`: `\xff\xd8\xff`.
  - `txt` / `md`: valid UTF-8 decoding with no NUL bytes.
- **Rationale:** Eliminates fragile OS-level `libmagic` binary dependencies across developer machines and slim Docker images while catching spoofed `.zip` -> `.docx` or `.txt` -> `.pdf` uploads accurately.
- **Alternatives considered:**
  - *`python-magic` (`libmagic`)*: Adds native shared-library packaging friction and frequently misclassifies OOXML Office documents as generic `application/zip`.

### 5. Real-Time SSE via Redis Pub/Sub + Capped Replay Stream
- **Decision:** Back `EventBus` with two Valkey/Redis primitives:
  - `XADD events:history MAXLEN ~ 1000 * <fields>` (produces monotonic stream IDs used as SSE `event_id` and enables `XRANGE` replay for `Last-Event-ID`).
  - `PUBLISH events:pipeline <json>` (low-latency fan-out to all connected FastAPI replicas).
  - `GET /api/v1/events` uses `sse-starlette` (`EventSourceResponse`), validates optional `collection_id` upfront (`404 COLLECTION_NOT_FOUND`), replays matching entries newer than `Last-Event-ID` from `events:history`, then streams live Pub/Sub messages filtered by `collection_id` with a `heartbeat` event every `SSE_HEARTBEAT_SECONDS` (default 15s) and headers `Cache-Control: no-cache`, `X-Accel-Buffering: no`.
- **Rationale:** Stateless across multiple FastAPI replicas (HPA-ready), zero extra message broker needed, and clean reconnect recovery.

### 6. Shared Queue Constants & Stream Payload Contract
- **Decision:** Centralize stream and consumer-group names in `app/core/constants.py`:
  - `STREAM_PARSE = "stream:parse"`, `STREAM_PARSE_DEAD = "stream:parse:dead"`, `GROUP_PARSE_WORKERS = "workers:parse"`
  - `STREAM_EMBED = "stream:embed"`, `STREAM_EMBED_DEAD = "stream:embed:dead"`, `GROUP_EMBED_WORKERS = "workers:embed"`
  - `CHANNEL_PIPELINE_EVENTS = "events:pipeline"`, `STREAM_EVENTS_HISTORY = "events:history"`
- **Rationale:** Changes 03 and 04 import these exact constants with zero drift.

### 7. Lightweight SeaweedFS Local Setup
- **Decision:** Run a single `chrislusf/seaweedfs` container in `docker-compose.yml` (`server -s3 -dir=/data -s3.port=8333 -s3.config=/etc/seaweedfs/s3.json`) alongside `postgres:16-alpine` and `valkey/valkey:7-alpine` (AOF enabled, `noeviction`). Configure `S3BlobStore` with `aioboto3` using `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, and `S3_REGION` (setting `S3_ENDPOINT_URL=""` automatically targets AWS S3).
- **Rationale:** Fits comfortably on a 16GB CPU laptop (<400MB RAM total for Postgres + Valkey + SeaweedFS) and uses the exact S3 protocol for cloud migration.

### 8. Contract Parity & Test Harness
- **Decision:** Include `app/core/contract.py` (`resolve_contract_path()` checking `CONTRACT_PATH` -> `../contracts/openapi.yaml` -> `../docketeer-store/contracts/openapi.yaml`) and `tests/test_contract_parity.py` asserting that FastAPI's generated OpenAPI matches all paths, HTTP methods, `operationId`s, response status codes, and core component schema names in `contracts/openapi.yaml`. Keep the default `pytest` suite fast and self-contained using async SQLite (`aiosqlite`) or an in-memory repository test double, `InMemoryBlobStore`, `fakeredis`, and `httpx.AsyncClient` — while testing PostgreSQL-specific partial-unique-index / Alembic migrations via an integration target against Docker Postgres.
- **Rationale:** Instant sub-second TDD loop on any laptop, plus full end-to-end verification against real PostgreSQL, Valkey, and SeaweedFS containers.

## Risks / Trade-offs

- **[Two-phase write between S3 and PostgreSQL without distributed transactions]** → Mitigation: Write S3 first, insert Postgres second, clean up S3 best-effort on DB failure/race collision, and enqueue Redis Stream last (only after Postgres commits).
- **[SQLite vs. PostgreSQL dialect differences (`JSONB`, partial unique indexes, `TIMESTAMPTZ`)]** → Mitigation: Use SQLAlchemy `JSON().with_variant(JSONB, "postgresql")`, define the partial unique index with `sqlite_where` + `postgresql_where` in ORM metadata, and verify Alembic migrations against real PostgreSQL 16 in Docker Compose.
- **[Redis Pub/Sub message gap between `XRANGE` replay and `SUBSCRIBE`]** → Mitigation: Subscribe to `events:pipeline` first (buffering live messages), then replay `XRANGE` from `Last-Event-ID`, deduplicating by `event_id` before flushing live events.
- **[`POST /api/v1/documents` streaming large files into memory if read naively]** → Mitigation: Read uploads in fixed 1 MiB chunks (`UploadFile.read(1024 * 1024)`), aborting immediately with `413 FILE_TOO_LARGE` the moment cumulative bytes exceed `MAX_FILE_SIZE_BYTES`.

## Migration Plan

1. Initialize `docketeer-backend` with `uv` (`pyproject.toml` + lockfile) and Alembic migration `0001_initial_collections_and_documents.py` (seeding `"default"` collection).
2. Run `docker compose up -d postgres valkey seaweedfs`, execute `uv run alembic upgrade head`, and start `api` (`docker compose up --build`).
3. Rollback of schema changes is supported cleanly via `uv run alembic downgrade base`.
