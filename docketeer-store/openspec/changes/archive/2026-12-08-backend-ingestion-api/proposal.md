# Proposal

## Why

With `contracts/openapi.yaml` finalized in `docketeer-store`, `docketeer-backend` needs the foundational FastAPI ingestion gateway and persistence infrastructure so clients can create collections, upload and deduplicate multi-format documents, stream real-time pipeline events, inspect or delete documents cleanly across stores, and verify OpenAPI contract parity before any worker or retrieval services are added.

## What Changes

- Bootstrap the Python 3.12 (`uv`) backend repository in `../docketeer-backend` (strictly keeping all application code, migrations, tests, Dockerfile, and Docker Compose out of `docketeer-store`).
- Implement the FastAPI HTTP API conforming to `contracts/openapi.yaml` under `/api/v1`:
  - `GET /api/v1/collections` and `POST /api/v1/collections` (with `"default"` seeded automatically).
  - `POST /api/v1/documents` (streamed multipart upload validation for `pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`, magic-byte/MIME checks, encrypted PDF pre-flight check, collection-scoped SHA-256 deduplication, `202 Accepted` enqueueing to `stream:parse`).
  - `GET /api/v1/documents` (cursor pagination + `collection_id`/`status` filters), `GET /api/v1/documents/{document_id}`, `GET /api/v1/documents/{document_id}/status` (with `Retry-After` on non-terminal states), and `DELETE /api/v1/documents/{document_id}` (`204 No Content` cleaning S3, PostgreSQL, and vector cleanup hook).
  - `GET /api/v1/events` (SSE stream backed by Redis Pub/Sub + capped replay history for `Last-Event-ID`, `heartbeat` keepalives, and proxy-safe headers).
  - `GET /api/v1/health` (live readiness checks for `postgres`, `redis`, `s3`, optional `qdrant`, and configured model-provider status reporting).
  - Contract-parity stub for `POST /api/v1/query` returning `503 Service Unavailable` (`MODEL_UNAVAILABLE`) so automated OpenAPI parity validation covers all 10 contract operations from day one.
- Introduce clean Hexagonal ports and adapters in `docketeer-backend`: `BlobStore` (`S3BlobStore` for SeaweedFS/AWS S3 via `aioboto3`), `MetadataStore` (PostgreSQL 16 via `SQLAlchemy async` + `asyncpg` + `Alembic`), `QueueBackend` & `EventBus` (Valkey/Redis 7 Streams + Pub/Sub), and `VectorCleanupPort` (Qdrant delete-by-document hook).
- Add a laptop-friendly `docker-compose.yml` (PostgreSQL 16, Valkey 7, SeaweedFS with S3 gateway, FastAPI `api`), multi-stage non-root `Dockerfile`, `.env.example`, `Makefile`, `ruff`/`mypy` configuration, and `pytest` suite including an OpenAPI parity test against `CONTRACT_PATH` (`../docketeer-store/contracts/openapi.yaml`).
- **Out of scope**: `worker-parse` (Docling/OCR parsing & chunking — Change 03), `worker-embed` (embeddings/BM25/Qdrant indexing — Change 04), real `POST /api/v1/query` retrieval/LLM execution (Change 05), React frontend (Change 06), GPU/Bedrock providers and Kubernetes/KEDA (Changes 07–08).

## Capabilities

### New Capabilities
- `ingestion-storage`: Durable PostgreSQL metadata store (`collections` with seeded `"default"` and `documents` with collection-scoped SHA-256 deduplication and cursor pagination) paired with S3-compatible object storage (`BlobStore` port over SeaweedFS/S3) and coordinated cross-store deletion across S3, PostgreSQL, and vector cleanup hook.
- `ingestion-queue-and-events`: Asynchronous parse-job enqueueing via Valkey/Redis Streams (`stream:parse` plus shared stream/group/DLQ constants for downstream workers) and real-time pipeline SSE streaming backed by Redis Pub/Sub with `Last-Event-ID` best-effort replay and periodic keepalive heartbeats.
- `upload-validation-and-api`: FastAPI ingestion HTTP gateway enforcing OpenAPI 3.1 contract parity, streamed multipart validation (batch/size limits, MIME + magic bytes, empty file, encrypted PDF detection), unified `Error` exception handling, live dependency health probes, and contract-preserving `POST /api/v1/query` stub.

### Modified Capabilities
<!-- No existing contract capabilities in openspec/specs/ are modified; contracts/openapi.yaml stays unchanged. -->

## Impact

- **Repository (`docketeer-store`)**: Adds OpenSpec planning artifacts under `openspec/changes/backend-ingestion-api/`. `contracts/openapi.yaml` is read-only.
- **Repository (`docketeer-backend`)**: Creates the full greenfield Python 3.12 backend scaffold (`app/`, `alembic/`, `tests/`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `.env.example`, `README.md`).
- **Runtime services (local dev)**: Introduces PostgreSQL 16, Valkey 7, and SeaweedFS (S3 gateway) containers sized for a 16GB CPU development machine and portable to AWS RDS, ElastiCache Valkey, and Amazon S3.
