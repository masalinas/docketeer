# Proposal

## Why

Hybrid retrieval in `docketeer-backend` currently fails to locate exact document sections—especially in cross-lingual queries (e.g., Spanish questions over English PDFs)—because `worker-embed` indexes sparse BM25 vectors with `fastembed` (`Qdrant/bm25`) while the `api` container lacks the `embed` extra and silently falls back to an incompatible `hash_bm25` index space. Compounding this mismatch, BM25 omits section headings, the default dev embedding model (`nomic-embed-text`) is English-centric, and the local reranker is disabled by default.

## What Changes

- **Strict BM25 encoder parity between `worker-embed` and `api`:** Bundle the `embed` extra (`fastembed`) and persistent `/cache/fastembed` cache volume in the `api` Docker target, align `SPARSE_ENCODER=fastembed` across `api` and `worker-embed` in both dev and GPU Compose profiles, and disable silent runtime fallback to `hash_bm25` when `fastembed` is explicitly configured (failing fast instead of returning mismatched lexical vectors).
- **Section-aware BM25 sparse indexing:** Encode section headings alongside chunk text (`"{section}\n{text}"` when `section` is present) during sparse vector generation in `worker-embed` so queries referencing section titles match lexically.
- **Multilingual dense embeddings (`bge-m3`) in dev defaults:** Switch default dev configuration (`.env.example`, `.env`, `docker-compose.yml`, `config.py`) from `nomic-embed-text` (768d) to `bge-m3` (1024d) for cross-lingual retrieval accuracy, and add an explicit opt-in flag (`QDRANT_AUTO_SWITCH_ALIAS`) so Qdrant's active alias can be safely updated when intentionally switching embedding models in dev.
- **Cached multilingual CPU reranking in dev (`FlashRank`):** Install the `rerank` extra in `builder-api`, enable `RERANKER_PROVIDER=flashrank` with `ms-marco-MultiBERT-L-12` by default in dev Compose/env templates, and persist FlashRank ONNX weights via `FLASHRANK_CACHE_DIR=/cache/flashrank` mounted to a named Docker volume.

## Capabilities

### New Capabilities
<!-- None; this change refines existing indexing and retrieval capabilities. -->

### Modified Capabilities
- `embedding-and-vector-indexing`: Require sparse BM25 encoding to include chunk section headings when present, enforce strict non-silent sparse encoder resolution in runtime when `fastembed` is requested, and support explicit opt-in alias switching when provisioning a new model-versioned Qdrant collection.
- `hybrid-retrieval-and-reranking`: Require query-time sparse encoding parity with ingestion-time `fastembed` encoding (no silent fallback to an incompatible hash vocabulary when `fastembed` is configured) and support configurable persistent cache directory for local CPU `FlashRank` reranking with multilingual cross-encoder support.

## Impact

- **`docketeer-backend` application code:** `app/workers/embed_processor.py`, `app/adapters/sparse_bm25.py`, `app/adapters/rerankers.py`, `app/adapters/provider_factory.py`, `app/adapters/qdrant_store.py`, `app/core/config.py`, `app/main.py`, `app/workers/embed_main.py`, and corresponding unit tests under `tests/`.
- **Container & Compose setup:** `docketeer-backend/Dockerfile`, `docketeer-backend/docker-compose.yml`, `docketeer-backend/docker-compose.gpu.yml`, `docketeer-backend/.env.example`, and local `.env`.
- **OpenAPI contract (`contracts/openapi.yaml`) & `docketeer-frontend`:** No breaking API or UI contract changes required.
- **Operational note:** Existing documents indexed with `nomic-embed-text` (768d) must be re-indexed after pulling `bge-m3` in Ollama and switching the `chunks_active` alias to `chunks_bge_m3_1024`.
