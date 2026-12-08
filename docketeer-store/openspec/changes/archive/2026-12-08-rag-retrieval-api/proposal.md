# Proposal

## Why

Documents now flow cleanly through the full two-pool ingestion pipeline (`worker-parse` -> `worker-embed` -> Qdrant hybrid index -> `ready`), yet `POST /api/v1/query` still returns a `503 MODEL_UNAVAILABLE` stub. Implementing the RAG retrieval, reranking, and streaming generation engine unlocks private, verifiable question answering over indexed collections with full source citations and brings `GET /api/v1/health` to full end-to-end readiness (`postgres`, `redis`, `s3`, `qdrant`, `embeddings`, `llm`, `reranker`).

## What Changes

- Extend the `VectorStore` port (`app/ports/vector_store.py`) and `QdrantVectorStore` adapter (`app/adapters/qdrant_store.py`) with hybrid dense + sparse BM25 search using Qdrant server-side Reciprocal Rank Fusion (`Fusion.RRF`) and mandatory `collection_id` (plus optional `document_ids`) payload filtering.
- Define Hexagonal inference ports in `docketeer-backend`:
  - `RerankerProvider` (`app/ports/reranker.py`) with adapters (`app/adapters/rerankers.py`) supporting local CPU FlashRank ONNX (`flashrank` optional extra), remote HTTP rerankers (Infinity / TEI `/rerank` for GPU on-prem), and a zero-dependency `noop`/disabled mode for lightweight CPU dev.
  - `LLMProvider` (`app/ports/llm.py`) with `OpenAICompatibleLLMProvider` (`app/adapters/openai_llm.py`) supporting OpenAI-compatible `/chat/completions` streaming and non-streaming calls (Ollama locally, vLLM/LiteLLM on-prem/cloud) plus `health_check()`.
- Implement `RagQueryService` (`app/services/rag_query.py`) orchestrating:
  - Collection existence verification in PostgreSQL (`404 COLLECTION_NOT_FOUND`).
  - Parallel query dense embedding (`EmbeddingProvider.embed_query`) + sparse BM25 encoding (`SparseEncoder.encode_query`).
  - Hybrid RRF retrieval (`top_k * oversample_factor`, capped) followed by reranking down to `top_k` and mapping to verifiable `SourceCitation` records.
  - Grounded prompt construction with bounded conversation `history`, explicit citation instructions (`[1]`, `[2]`, ...), and safe no-hallucination handling when zero chunks match.
  - Dual output modes on `POST /api/v1/query` (`app/api/v1/query.py`): synchronous JSON (`QueryResponse`) when `stream: false`, and ordered SSE streaming (`sources` -> `token`* -> `done` or mid-stream `error`) when `stream: true`.
- Wire live `llm` and `reranker` readiness probes into `HealthService` (`app/services/health.py`) and `create_app` (`app/main.py`), update `docker-compose.yml` (`api` wired with `LLM_*`, `RERANKER_*`, `EMBEDDING_*`, `QDRANT_*` and `host.docker.internal` for local Ollama), `.env.example`, `pyproject.toml` (`rerank` optional extra), `README.md`, and add comprehensive unit + full-lifecycle API tests (`upload -> parse -> embed -> hybrid query JSON & SSE`).
- **Out of scope**: React web frontend (Change 06), RTX 5090 GPU Compose profiles / AWS Bedrock adapters (Change 07), and Kubernetes/KEDA/OTel hardening (Change 08). `contracts/openapi.yaml` is NOT modified.

## Capabilities

### New Capabilities
- `hybrid-retrieval-and-reranking`: Hybrid dense + sparse BM25 vector search with Qdrant server-side RRF fusion, strict multi-tenant `collection_id` and optional `document_ids` filtering, and pluggable Hexagonal `RerankerProvider` (local CPU FlashRank ONNX, remote HTTP reranker, or disabled passthrough).
- `rag-generation-and-streaming`: Grounded RAG query orchestration over Hexagonal `LLMProvider`, bounded multi-turn history, verifiable `SourceCitation` mapping, zero-hit safe responses, live `POST /api/v1/query` synchronous JSON and SSE (`sources`/`token`/`done`/`error`) streaming, and live `llm`/`reranker` health probes.

### Modified Capabilities
<!-- No existing capabilities in openspec/specs/ are modified; contracts/openapi.yaml stays unchanged. -->

## Impact

- **Repository (`docketeer-store`)**: Adds OpenSpec planning artifacts under `openspec/changes/rag-retrieval-api/`.
- **Repository (`docketeer-backend`)**: Adds `app/ports/llm.py`, `app/ports/reranker.py`, `app/adapters/openai_llm.py`, `app/adapters/rerankers.py`, `app/services/rag_query.py`; updates `app/ports/vector_store.py`, `app/adapters/qdrant_store.py`, `app/api/v1/query.py`, `app/api/deps.py`, `app/services/health.py`, `app/main.py`, `app/core/config.py`, `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `README.md`, and `tests/`.
- **Runtime**: Completes the entire backend RAG platform locally on a 16GB CPU laptop (Ollama + Qdrant + FastEmbed BM25 + optional FlashRank) while keeping every inference boundary swappable for RTX 5090 vLLM/Infinity or AWS Bedrock.
