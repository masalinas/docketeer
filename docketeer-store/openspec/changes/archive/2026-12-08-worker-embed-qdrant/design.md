# Design

## Context

See `proposal.md` (Why) for motivation and `specs/*/spec.md` for normative requirements.

Change 03 (`worker-parse-docling`) delivered the reusable Redis Streams worker runtime (`app/workers/base.py`) and Pool 1 (`worker-parse`), which persists `parsed/{document_id}/chunks.jsonl` to SeaweedFS (S3) and enqueues messages onto `stream:embed`. Change 04 completes the ingestion pipeline by implementing Pool 2 (`worker-embed`), Hexagonal dense/sparse embedding adapters, and hybrid Qdrant vector indexing inside `docketeer-backend`.

## Goals / Non-Goals

**Goals:**
- Reuse `app/workers/base.py` (`StreamWorker`, `DocumentLockLease`) for `worker-embed` with zero duplicated stream/lock/DLQ boilerplate.
- Establish `EmbeddingProvider`, `SparseEncoder`, and `VectorStore` ports that Change 05 (`rag-retrieval-api`) and Change 07 (`gpu-and-cloud-providers`) reuse directly without breaking interfaces.
- Configure Qdrant for production scale from day one: named `dense` + `sparse` (BM25 IDF) vectors, `on_disk=True`, optional `int8` scalar quantization, indexed payload fields (`collection_id`, `document_id`, `ingestion_version`), model-versioned collections with an active alias, and atomic versioned upserts.
- Keep `worker-embed` lightweight enough to run alongside local Ollama on a 16GB CPU laptop while scaling horizontally via `--scale worker-embed=N`.

**Non-Goals:**
- Implementing hybrid search, RRF fusion, reranking, or LLM generation behind `POST /api/v1/query` (Change 05).
- Adding AWS Bedrock or vLLM/Infinity GPU Compose profiles (Change 07).
- Modifying `contracts/openapi.yaml` (all lifecycle states and health dependency fields already exist in v1).

## Decisions

### 1. Hexagonal Embedding & Sparse Ports (`app/ports/embeddings.py`, `app/ports/vector_store.py`)
- **Decision:** Separate dense and sparse vector generation into two cohesive protocols:
  - `EmbeddingProvider`: `model_name`, `dimension`, `embed_documents(texts)`, `embed_query(text)`, `health_check()`.
  - `SparseEncoder`: `encode_documents(texts) -> list[SparseVector]`, `encode_query(text) -> SparseVector`.
  - `VectorStore`: `ensure_collection(dimension)`, `upsert_document_chunks(document_id, points, ingestion_version)`, `delete_document_vectors(document_id)`, `health_check()`.
- **Rationale:** Keeping `embed_query` and `encode_query` on the exact same ports guarantees query-time vectors in Change 05 match ingestion-time vectors identically.

### 2. OpenAI-Compatible & Ollama Dense Embedding Adapter (`app/adapters/openai_embeddings.py`)
- **Decision:** Implement `OpenAICompatibleEmbeddingProvider` using async `httpx.AsyncClient` with bounded concurrency (`asyncio.Semaphore(EMBEDDING_CONCURRENCY)`), timeout (`EMBEDDING_TIMEOUT_SECONDS`), and two wire modes controlled by `EMBEDDING_PROVIDER`:
  - `openai_compatible` (default): `POST {base_url}/embeddings` (`Authorization: Bearer {api_key}`), compatible with Ollama (`/v1/embeddings`), Infinity, HuggingFace TEI, vLLM, and LiteLLM Proxy.
  - `ollama`: `POST {base_url}/api/embed` (native Ollama batch embed endpoint).
  - Strictly validates `len(embeddings) == len(texts)` and `len(vec) == dimension`, raising permanent `EmbeddingFailedError` on 4xx or dimension mismatch and transient `EmbeddingTransientError` on 429/5xx/network timeouts.
  - `health_check()` performs a lightweight `GET` against `{base_url}/models` (or `/api/tags` for native Ollama).
- **Alternatives considered:**
  - *Hard-coding `ollama` Python SDK*: Locks ingestion to Ollama only and breaks portability to Infinity/TEI/vLLM/LiteLLM.

### 3. Local CPU BM25 Sparse Encoder (`app/adapters/sparse_bm25.py`)
- **Decision:** Implement `FastEmbedSparseEncoder` supporting two modes via `SPARSE_ENCODER`:
  - `fastembed` (default in `worker-embed` container): uses `fastembed.SparseTextEmbedding(model_name="Qdrant/bm25")` running on CPU via `asyncio.to_thread` (installed via optional `[project.optional-dependencies] embed` extra so `api` stays slim).
  - `hash_bm25` (zero-dependency pure-Python fallback used in unit tests and ultra-lightweight dev): tokenizes Unicode words (lowercased, stopword-filtered), hashes terms into a deterministic 30-bit vocabulary space, and computes sublinear term-frequency weights (`1 + log(tf)`), which pairs cleanly with Qdrant's server-side `Modifier.IDF`.
- **Rationale:** Gives true BM25 hybrid retrieval on CPU with zero GPU VRAM consumption and sub-second deterministic unit tests.

### 4. Model-Versioned Qdrant Collections + Active Alias + Atomic Upsert (`app/adapters/qdrant_store.py`)
- **Decision:**
  - Derive physical collection name `chunks_{model_slug}_{dimension}` (e.g., `chunks_nomic_embed_text_768`) and point alias `QDRANT_COLLECTION` (default `chunks_active`) to it when provisioning.
  - Configure named vectors:
    - `"dense"`: `VectorParams(size=dimension, distance=Distance.COSINE, on_disk=True)`
    - `"sparse"`: `SparseVectorParams(modifier=Modifier.IDF)`
  - Enable `ScalarQuantization(type=INT8, always_ram=True)` when `QDRANT_QUANTIZATION_ENABLED=true`.
  - Create `KEYWORD` payload indexes idempotently on `collection_id`, `document_id`, and `ingestion_version`.
  - **Atomic versioned upsert**: generate a fresh `ingestion_version` UUID per run, deterministic point IDs `uuid5(NAMESPACE_URL, f"{document_id}:{chunk_index}:{ingestion_version}")`, upsert in batches of `QDRANT_UPSERT_BATCH_SIZE` (`128`), and then delete stale points matching `must=[document_id == doc_id]` and `must_not=[ingestion_version == current_version]`.
- **Rationale:** Guarantees zero-downtime re-indexing, eliminates ghost chunks when chunk counts shrink, and enables seamless future migration between embedding models via alias swap without re-running OCR.

### 5. Pool 2 Embed Worker (`app/workers/embed_processor.py`, `app/workers/embed_main.py`)
- **Decision:** Consume `stream:embed` (`workers:embed`) using `StreamWorker` (`app/workers/base.py`):
  1. Skip + `XACK` deleted or already-`ready` documents (idempotent).
  2. Poison-pill guard (`delivery_count > EMBED_WORKER_MAX_ATTEMPTS`) -> mark `failed` (`EMBEDDING_FAILED`), DLQ `stream:embed:dead`, SSE `failed`, `XACK`.
  3. Acquire `DocumentLockLease` (`doc:lock:embed:{document_id}`).
  4. Download and parse `parsed/{document_id}/chunks.jsonl` from S3; missing object -> permanent `DOCUMENT_NOT_FOUND`, empty/corrupt JSONL -> permanent `EMBEDDING_FAILED`.
  5. Batch chunks (`EMBEDDING_BATCH_SIZE=32`): embed `chunk.contextualized_text` (dense) and `chunk.text` (sparse), emitting `document.progress` SSE events after each batch.
  6. Transition DB `status="indexing"`, emit `document.status_changed`.
  7. `ensure_collection(dimension)` + `upsert_document_chunks(...)` in Qdrant.
  8. Transition DB `status="ready"` (`progress=100.0`, `completed_at=now`), emit `document.status_changed` (`indexing -> ready`), and **only then** `XACK stream:embed`.

### 6. Docker Compose & Health Integration
- **Decision:** Add `qdrant/qdrant:v1.13.4` (`docketeer_qdrant_data` volume, ports `6333`/`6334`) and horizontally scalable `worker-embed` (`target: worker-embed` in `Dockerfile` installing `--extra embed`, no PyTorch/Docling; `extra_hosts: ["host.docker.internal:host-gateway"]` so it reaches local Ollama at `http://host.docker.internal:11434/v1` out of the box). Wire optional `EmbeddingProvider` health probe into `app/services/health.py` when `EMBEDDING_BASE_URL` is configured.

## Risks / Trade-offs

- **[Ollama single-GPU/CPU contention when scaling `worker-embed`]** → Mitigation: Keep default `EMBED_WORKER_CONCURRENCY=2` and `EMBEDDING_CONCURRENCY=2` with micro-batching (`EMBEDDING_BATCH_SIZE=32`) so workers throttle politely against local Ollama while scaling effortlessly against Infinity/TEI or AWS Bedrock.
- **[`qdrant/qdrant` container image lacks `curl`/`wget` in some tags]** → Mitigation: Use Qdrant's built-in `/healthz` check via bash TCP probe (`exec 3<>/dev/tcp/127.0.0.1/6333`) or pinned image check verified via `docker compose config`.
- **[Stale Qdrant collection alias pointing to an older model dimension after user changes `EMBEDDING_MODEL`]** → Mitigation: `ensure_collection` creates the new physical `chunks_{model}_{dim}` collection and logs clearly if the alias already points elsewhere; explicit alias swap stays clean and non-destructive.

## Migration Plan

No PostgreSQL schema migration is needed (`documents` already has `status`, `progress`, `chunk_count`, `completed_at`, `error_json`).
1. Add ports, adapters, `embed_processor.py`, `embed_main.py`, and health probe wiring in `docketeer-backend`.
2. Verify all unit tests, `ruff`, `mypy`, and full-pipeline E2E test (`POST /documents` -> `worker-parse` -> `worker-embed` -> `ready` -> `DELETE`).
3. Update `Dockerfile`, `docker-compose.yml`, `.env.example`, `Makefile`, and `README.md`, validating `docker compose config`.
