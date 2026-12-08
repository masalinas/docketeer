# Design

## Context

See `proposal.md` (Why) for motivation and `specs/*/spec.md` for normative requirements.

Changes 02–04 established the ingestion API, Pool 1 (`worker-parse`), and Pool 2 (`worker-embed`), indexing every document chunk into Qdrant (`chunks_active` alias -> `chunks_{model}_{dim}`) with named `dense` (cosine) and `sparse` (BM25 IDF) vectors plus `collection_id`, `document_id`, `filename`, `page_number`, `section`, `text`, `contextualized_text`, and `chunk_index` payloads. Change 05 completes the backend RAG platform inside `docketeer-backend` by implementing hybrid search, reranking, grounded LLM streaming generation, and live inference readiness probes.

## Goals / Non-Goals

**Goals:**
- Reuse `EmbeddingProvider.embed_query` and `SparseEncoder.encode_query` (already defined in Change 04) so query-time vectors match ingestion-time vectors identically.
- Implement Qdrant native hybrid retrieval (`query_points` with `Prefetch` on `dense` + `sparse` and server-side `FusionQuery(fusion=Fusion.RRF)`) with strict `collection_id` and optional `document_ids` filters.
- Establish clean Hexagonal `RerankerProvider` and `LLMProvider` ports that Change 07 (`gpu-and-cloud-providers`) can back with vLLM, Infinity/TEI, or AWS Bedrock without touching `RagQueryService` or FastAPI routes.
- Preserve 100% parity with `contracts/openapi.yaml` for both JSON (`stream: false`) and SSE (`stream: true`: `sources`, `token`, `done`, `error`) responses on `POST /api/v1/query`.

**Non-Goals:**
- Building the React chat/upload frontend (Change 06).
- Adding GPU Docker Compose profiles or AWS Bedrock SDK adapters (Change 07).
- Adding query-result caching or Prometheus/OTel exporters (Change 08).

## Decisions

### 1. Hybrid RRF Search on `VectorStore` (`app/ports/vector_store.py`, `app/adapters/qdrant_store.py`)
- **Decision:** Add `RetrievedChunk` dataclass and `hybrid_search(dense_vector, sparse_vector, collection_id, document_ids=None, limit=24) -> list[RetrievedChunk]` to `VectorStore` and `QdrantVectorStore`.
- **Implementation:** Use Qdrant's native `query_points(collection_name=self._alias_name, prefetch=[Prefetch(query=dense_vector, using="dense", filter=flt, limit=prefetch_limit), Prefetch(query=qmodels.SparseVector(...), using="sparse", filter=flt, limit=prefetch_limit)], query=qmodels.FusionQuery(fusion=qmodels.Fusion.RRF), limit=limit, with_payload=True)`.
- **Edge cases:**
  - If `collection_exists(self._alias_name)` is `False` (no documents indexed yet), return `[]` cleanly instead of crashing with a Qdrant 404.
  - Always include `FieldCondition(key="collection_id", match=MatchValue(value=collection_id))`. When `document_ids` is non-empty, add `FieldCondition(key="document_id", match=MatchAny(any=[str(d) for d in document_ids]))`.
- **Alternatives considered:**
  - *Client-side RRF over two separate search calls*: Doubles network round-trips and duplicates score-fusion logic that Qdrant executes natively in Rust.

### 2. Hexagonal `RerankerProvider` Port & Adapters (`app/ports/reranker.py`, `app/adapters/rerankers.py`)
- **Decision:** Define `RerankerProvider` with `is_enabled: bool`, `rerank(query: str, candidates: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]`, and `health_check() -> None`. Provide three adapters selected via `RERANKER_PROVIDER=disabled|flashrank|http`:
  - `NoopReranker` (`disabled`, default in ultra-lightweight dev): returns `candidates[:top_k]` unchanged; `is_enabled = False` so `GET /api/v1/health` reports `reranker: disabled` (`200 degraded` instead of `503`).
  - `FlashRankReranker` (`flashrank`, installed via optional `[project.optional-dependencies] rerank = ["flashrank>=0.2.10"]`): runs ONNX cross-encoder (`ms-marco-MiniLM-L-12-v2` by default) on CPU via `asyncio.to_thread`, keeping GPU VRAM free and falling back gracefully with a warning if `flashrank` is absent.
  - `HttpRerankerProvider` (`http`): calls `POST {RERANKER_BASE_URL}/rerank` (compatible with Infinity, HuggingFace TEI, Cohere-style rerank APIs) with timeout and optional Bearer API key, so switching from CPU dev to RTX 5090 `bge-reranker-v2-m3` is purely configuration.
- **Resilience:** Because reranking is a quality enhancer on top of RRF, if a live rerank call times out transiently during a query, log a warning and optionally fall back to RRF ordering (`RERANKER_FALLBACK_ON_ERROR=true` by default) so user queries degrade gracefully rather than failing outright, while `health_check()` still reports `degraded`/`unavailable` accurately.

### 3. Hexagonal `LLMProvider` Port & OpenAI-Compatible Adapter (`app/ports/llm.py`, `app/adapters/openai_llm.py`)
- **Decision:** Define `ChatMessage(role, content)`, `LLMResult(text, model, finish_reason, prompt_tokens, completion_tokens, total_tokens)`, `LLMStreamChunk(delta, finish_reason, prompt_tokens, completion_tokens, total_tokens)`, and `LLMProvider` with `model_name`, `generate(messages, temperature, max_tokens)`, `stream(messages, temperature, max_tokens)`, and `health_check()`.
- **Implementation:** Implement `OpenAICompatibleLLMProvider` using `httpx.AsyncClient` against `POST {LLM_BASE_URL}/chat/completions` (`Authorization: Bearer {LLM_API_KEY}`):
  - Works seamlessly with local Ollama (`/v1/chat/completions`, default model `qwen2.5:3b` or `llama3.2:3b`), on-prem vLLM (`Qwen2.5-14B-Instruct-AWQ`), and LiteLLM Proxy.
  - Non-streaming (`stream: false`): parses `choices[0].message.content`, `finish_reason`, and `usage`.
  - Streaming (`stream: true`, `stream_options: {"include_usage": true}` when supported): parses SSE `data: {...}` lines until `data: [DONE]`, yielding incremental `delta` chunks and final usage/finish_reason.
  - Maps network errors, timeouts, 429, and 5xx to `ModelUnavailableError` (`503 MODEL_UNAVAILABLE` or `RateLimitedError` on 429).
  - `health_check()` probes `GET {LLM_BASE_URL}/models`.

### 4. Grounded Prompting, Citation Mapping & `RagQueryService` (`app/services/rag_query.py`)
- **Decision:**
  - Verify `collection_id` exists in PostgreSQL via `CollectionRepository.exists(collection_id)` before running retrieval; missing collection raises `CollectionNotFoundError` (`404 COLLECTION_NOT_FOUND`).
  - Run `embed_query(query)` and `encode_query(query)` concurrently via `asyncio.gather`.
  - Retrieve `candidate_limit = min(50, max(top_k * settings.rag_retrieval_oversample_factor, top_k))` chunks from `VectorStore.hybrid_search(...)`.
  - Rerank down to `top_k` via `RerankerProvider.rerank(...)`.
  - Map each final chunk to `SourceCitation` (truncating `excerpt` cleanly to `<= 600` chars).
  - **Zero-hit shortcut:** If `sources` is empty, return a deterministic grounded message (`"No relevant information was found in the selected documents for this query."`) without invoking the LLM (preventing ungrounded hallucinations and saving latency/tokens); in SSE mode emit `sources` (`[]`), one `token` event with that message, and `done` (`finish_reason: "stop"`).
  - **Prompt assembly:** System prompt instructs the assistant to answer strictly using the numbered context blocks `[1] (filename, page, section)\n<text>`, cite sources inline as `[1]`, `[2]`, and state clearly if the provided context does not answer the question. Append bounded `payload.history` turns (`user`/`assistant`), followed by the final user turn containing the context blocks and `payload.query`.
  - **Pre-stream vs. mid-stream error boundary:** Collection check, query embedding, hybrid search, and reranking all execute **before** returning the `EventSourceResponse` for `stream: true`. Therefore, any missing collection (`404`), Qdrant outage (`503 VECTOR_STORE_UNAVAILABLE`), embedding outage (`503 EMBEDDING_FAILED`), or unconfigured LLM (`503 MODEL_UNAVAILABLE`) returns a clean HTTP error envelope. Once SSE headers are sent, the generator emits `sources`, streams `token` deltas with sequential `index` (`0, 1, 2, ...`), and finishes with `done`; any exception during LLM streaming emits a terminal `error` SSE event (`QueryErrorEvent`) and terminates cleanly.

### 5. Live Health Diagnostics & Docker Compose Wiring
- **Decision:** Extend `HealthService` (`app/services/health.py`) and `create_app` (`app/main.py`) with optional `llm_provider: LLMProvider | None` and `reranker: RerankerProvider | None`:
  - `llm`: probed live when `LLM_BASE_URL` is configured (critical dependency -> `503 unhealthy` if unreachable); `disabled` when unset.
  - `reranker`: probed live when `reranker.is_enabled` is `True`; if unreachable, reported as `degraded` (non-fatal `200 degraded` because queries fall back to RRF cleanly) or `disabled` when `RERANKER_PROVIDER=disabled`.
  - Update `docker-compose.yml` so `api` also receives `LLM_*`, `RERANKER_*`, `SPARSE_ENCODER`, and `EMBEDDING_BASE_URL` defaults pointing to `host.docker.internal:11434/v1` (or empty when overridden) for plug-and-play local Ollama dev.

## Risks / Trade-offs

- **[Ollama cold-start model load latency on 16GB CPU laptop]** → Mitigation: Default `LLM_TIMEOUT_SECONDS=120.0` for generation and stream tokens via SSE immediately after retrieval so users see citations (`sources` event) within ~200ms even while the local LLM warms up.
- **[Ollama `/v1/chat/completions` may ignore `stream_options.include_usage` on older versions]** → Mitigation: Keep `prompt_tokens`, `completion_tokens`, and `total_tokens` nullable in `QueryUsage` (already nullable in `contracts/openapi.yaml`) and always populate `latency_ms`.
- **[Large `api` image size if `flashrank` + ONNX runtime is bundled unconditionally]** → Mitigation: Keep `flashrank` in an optional `[project.optional-dependencies] rerank` extra and default `RERANKER_PROVIDER=disabled` in the slim `api` image (easily enabled with `RERANKER_PROVIDER=http` for Infinity/TEI or `--extra rerank` for CPU FlashRank).

## Migration Plan

No PostgreSQL schema migration is needed.
1. Add `LLMProvider` / `RerankerProvider` ports & adapters, extend `VectorStore` / `QdrantVectorStore` with `hybrid_search`, and implement `RagQueryService`.
2. Replace the `POST /api/v1/query` stub in `app/api/v1/query.py` and wire `llm` + `reranker` into `HealthService` and `create_app`.
3. Update `docker-compose.yml`, `.env.example`, `pyproject.toml`, and `README.md`, and run full unit + E2E tests (`upload -> parse -> embed -> hybrid query JSON & SSE`).
