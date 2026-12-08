# Proposal

## Why

With Pool 1 (`worker-parse`) now persisting structured chunks to `parsed/{document_id}/chunks.jsonl` in S3 and publishing jobs to `stream:embed`, documents stop at `embedding` status. Implementing Pool 2 (`worker-embed`) completes the entire asynchronous ingestion pipeline end to end: generating dense embeddings via a Hexagonal `EmbeddingProvider` (Ollama / OpenAI-compatible locally, portable to Infinity/vLLM/Bedrock), generating local CPU BM25 sparse vectors, and performing atomic versioned hybrid upserts into Qdrant so documents reach `ready` status and become immediately searchable.

## What Changes

- Define Hexagonal ports in `docketeer-backend`:
  - `EmbeddingProvider` & `SparseEncoder` (`app/ports/embeddings.py`) shared by ingestion (Change 04) and query retrieval (Change 05).
  - `VectorStore` (`app/ports/vector_store.py`) unifying hybrid collection provisioning, atomic versioned chunk upsert, document deletion, and health probes.
- Implement local/portable adapters:
  - `OpenAICompatibleEmbeddingProvider` (`app/adapters/openai_embeddings.py`) supporting Ollama (`/v1/embeddings` and `/api/embed`) and OpenAI-compatible servers (Infinity/TEI/vLLM/LiteLLM) with batching, concurrency semaphore, timeout, dimension validation, and transient vs. permanent error classification.
  - `FastEmbedSparseEncoder` (`app/adapters/sparse_bm25.py`) producing CPU BM25 sparse vectors via FastEmbed (`Qdrant/bm25`) with a deterministic lightweight fallback for fast offline unit tests.
  - `QdrantVectorStore` (`app/adapters/qdrant_store.py`) managing model-versioned Qdrant collections (`chunks_{model}_{dim}`) aliased to `QDRANT_COLLECTION` (`chunks_active`), named `dense` (cosine, on-disk, optional `int8` scalar quantization) + `sparse` (BM25 IDF) vectors, payload indexes (`collection_id`, `document_id`, `ingestion_version`), and atomic versioned upserts (upsert new version -> delete stale version points).
- Implement Pool 2 (`worker-embed`) reusing `app/workers/base.py` (`StreamWorker` + `DocumentLockLease` + `XAUTOCLAIM` + heartbeat + graceful shutdown):
  - `EmbedJobProcessor` (`app/workers/embed_processor.py`) and daemon entrypoint `app/workers/embed_main.py` (`python -m app.workers.embed_main`) consuming `stream:embed` (`workers:embed`), reading `parsed/{document_id}/chunks.jsonl` from S3, batching dense + sparse embeddings with `document.progress` SSE updates, transitioning `embedding -> indexing -> ready`, handling idempotent redelivery, deleted documents, transient retries, and `stream:embed:dead` DLQ routing.
- Add `qdrant` and horizontally scalable `worker-embed` services to `docker-compose.yml` (with `host.docker.internal` mapping for host Ollama), add slim `worker-embed` build target in `Dockerfile` and `embed` extra in `pyproject.toml`, wire live `embeddings` and `qdrant` readiness probes into `GET /api/v1/health`, and add comprehensive unit + E2E ingestion pipeline tests (`POST /documents` -> `worker-parse` -> `worker-embed` -> `ready`).
- **Out of scope**: `POST /api/v1/query` hybrid search, reranking, and LLM generation (Change 05), React frontend (Change 06), RTX 5090 GPU profiles / AWS Bedrock adapters (Change 07), and Kubernetes/KEDA manifests (Change 08). `contracts/openapi.yaml` is NOT modified.

## Capabilities

### New Capabilities
- `embedding-and-vector-indexing`: Hexagonal dense `EmbeddingProvider` (Ollama / OpenAI-compatible batched client with dimension validation and concurrency control), CPU BM25 `SparseEncoder`, and `QdrantVectorStore` supporting hybrid dense+sparse named vectors, quantization, payload indexes, model-versioned collections with active alias, and atomic versioned document upsert.
- `embed-worker-runtime`: Horizontally scalable Pool 2 Redis Streams worker (`workers:embed` on `stream:embed`) reading `chunks.jsonl` from S3, orchestrating `embedding -> indexing -> ready` with batched `document.progress` SSE updates, idempotent redelivery, transient retries, poison-pill protection, `stream:embed:dead` DLQ routing, and live Qdrant/embeddings health diagnostics.

### Modified Capabilities
<!-- No existing capabilities in openspec/specs/ are modified; contracts/openapi.yaml stays unchanged. -->

## Impact

- **Repository (`docketeer-store`)**: Adds OpenSpec planning artifacts under `openspec/changes/worker-embed-qdrant/`.
- **Repository (`docketeer-backend`)**: Adds `app/ports/embeddings.py`, `app/ports/vector_store.py`, `app/adapters/openai_embeddings.py`, `app/adapters/sparse_bm25.py`, `app/adapters/qdrant_store.py`, `app/workers/embed_processor.py`, `app/workers/embed_main.py`; updates `app/core/config.py`, `app/core/exceptions.py`, `app/services/health.py`, `app/main.py`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `Makefile`, `README.md`, and `tests/`.
- **Runtime**: Completes the full local ingestion pipeline (`queued -> parsing -> chunking -> embedding -> indexing -> ready`) with Qdrant and Ollama running privately on a 16GB CPU machine and scaling horizontally via `--scale worker-embed=N`.
