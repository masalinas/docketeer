# Proposal

## Why

With `backend-ingestion-api` now persisting raw uploads to SeaweedFS (S3) and publishing parse jobs to `stream:parse`, documents currently stay in `queued` status. Introducing the horizontally scalable Pool 1 parse/OCR worker (`worker-parse`) completes the first asynchronous processing stage: extracting layout-aware Markdown and tables locally via Docling with selective OCR, producing structure-aware contextual chunks saved to S3 (`parsed/{document_id}/`), and handing off ready chunks to `stream:embed` so future embedding or model migrations never require re-running OCR.

## What Changes

- Introduce a reusable Redis Streams consumer-group worker framework in `docketeer-backend` (`app/workers/`) supporting `XREADGROUP`, concurrency throttling via `asyncio.Semaphore`, per-document distributed locks with PEL lease renewal (`XCLAIM ... JUSTID`), orphan recovery (`XAUTOCLAIM`), transient retries vs. permanent dead-letter routing (`stream:parse:dead`), poison-pill `MAX_ATTEMPTS` guard, graceful `SIGTERM`/`SIGINT` drain, and container liveness heartbeat.
- Add a Hexagonal `DocumentParser` port (`app/ports/parser.py`) and local implementation (`app/adapters/docling_parser.py`) combining:
  - Fast structural Markdown/text parsing for `.txt` and `.md` files.
  - Local Docling parsing with **selective OCR routing** (`auto | always | never`): inspecting PDF text density via `pypdfium2` to take the fast native-text path when selectable text is present and enabling OCR only for scanned PDFs/pages or raster images (`png`, `jpg`), while preserving tables and headings.
  - Structure-aware contextual chunking (`HybridChunker`) producing `ParsedChunk` records with `page_number`, `section` breadcrumb, `chunk_index`, and heading-enriched `contextualized_text`.
- Persist parsed outputs to S3 under `parsed/{document_id}/` (`document.md`, `document.json`, `chunks.jsonl`), update PostgreSQL metadata (`status`, `page_count`, `chunk_count`, `progress`, `error_json`), emit real-time SSE `document.status_changed` / `document.progress` events via `EventBus`, and enqueue `stream:embed` jobs with at-least-once semantics (`XACK` only after persistence and hand-off succeed).
- Extend `docketeer-backend`'s `Dockerfile` (separate lightweight `api` target vs. `worker-parse` target carrying Docling dependencies so the API image stays slim), `docker-compose.yml` (horizontally scalable `worker-parse` service with `--scale worker-parse=N`), `Makefile`, `.env.example`, `README.md`, and `pytest` suite (including worker resilience, DLQ, `XAUTOCLAIM`, idempotency, parallel consumers, and parser unit tests).
- **Out of scope**: `worker-embed` consuming `stream:embed`, Ollama/FastEmbed embeddings, and Qdrant indexing (Change 04), `POST /api/v1/query` retrieval/LLM (Change 05), React frontend (Change 06), GPU/vLLM/Bedrock/Kubernetes/KEDA (Changes 07–08). `contracts/openapi.yaml` is NOT modified.

## Capabilities

### New Capabilities
- `parse-worker-runtime`: Horizontally scalable Redis Streams consumer-group runtime for `stream:parse` (`workers:parse`) with concurrency control, distributed lock and PEL lease renewal, orphan job recovery (`XAUTOCLAIM`), transient retry vs. permanent DLQ routing (`stream:parse:dead`), idempotent redelivery, graceful shutdown, and heartbeat liveness.
- `document-parsing-and-chunking`: Local multi-format document parsing (`pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`) with selective OCR routing, layout/table preservation, structure-aware contextual chunking, durable S3 storage of `parsed/{document_id}/{document.md, document.json, chunks.jsonl}`, lifecycle state/SSE event updates, and `stream:embed` hand-off.

### Modified Capabilities
<!-- No existing capabilities in openspec/specs/ are modified; contracts/openapi.yaml stays unchanged. -->

## Impact

- **Repository (`docketeer-store`)**: Adds OpenSpec planning artifacts under `openspec/changes/worker-parse-docling/`.
- **Repository (`docketeer-backend`)**: Adds `app/ports/parser.py`, `app/adapters/docling_parser.py`, `app/workers/` (`base.py`, `parse_processor.py`, `parse_main.py`), updates `app/db/repositories.py` (status/progress/metrics/failure update helpers), `app/ports/queue.py` & `app/adapters/redis_queue.py` (`enqueue_embed_job`), `app/core/config.py`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `.env.example`, `README.md`, and new test suites under `tests/`.
- **Runtime**: Enables horizontal worker scaling via `docker compose up --scale worker-parse=N` while keeping the `api` image free of Docling/PyTorch weight.
