# rag-generation-and-streaming Specification

## Purpose

Defines grounded RAG answer generation with verifiable source citations, multi-turn conversation history, dual JSON and SSE streaming on `POST /api/v1/query`, and live LLM and reranker readiness probes on `GET /api/v1/health`.

## Requirements

### Requirement: Grounded answer generation with verifiable citations and history
The query service SHALL assemble a grounded prompt from the top retrieved chunks and bounded conversation `history`, instruct the LLM to cite supporting chunks inline, and return verifiable `SourceCitation` entries (`document_id`, `filename`, `page_number`, `section`, `excerpt`, `score`, `chunk_index`).

#### Scenario: Synchronous RAG query returns grounded answer and citations
- **WHEN** a client sends `POST /api/v1/query` with `stream: false` for an existing collection containing indexed chunks
- **THEN** the API MUST return `200 OK` (`application/json`) containing `query_id`, a grounded `answer`, non-empty `sources` matching the retrieved chunks, the active `model`, and `usage` with `latency_ms`

#### Scenario: Querying an unknown collection returns 404
- **WHEN** a client sends `POST /api/v1/query` referencing a `collection_id` that does not exist
- **THEN** the API MUST return `404 Not Found` with error code `COLLECTION_NOT_FOUND` before invoking retrieval or generation

#### Scenario: Zero matching chunks produces safe grounded fallback
- **WHEN** hybrid retrieval returns zero chunks for the requested collection or document filter
- **THEN** the API MUST return a clear grounded response stating that no supporting information was found with `sources: []` rather than hallucinating citations

### Requirement: Ordered SSE streaming with mid-stream error handling
When `stream` is `true` (default), `POST /api/v1/query` SHALL return `200 OK` (`text/event-stream`) emitting `sources` first, followed by sequential `token` events (`delta`, `index`), and terminating with `done` (`query_id`, `finish_reason`, `model`, `usage`) or `error` (`Error`).

#### Scenario: Streaming retrieved citations and generated tokens
- **WHEN** a client sends `POST /api/v1/query` with `stream: true` and the LLM streams tokens
- **THEN** the API MUST emit a `sources` SSE event first, zero or more `token` events with monotonically increasing `index`, and a terminal `done` event

#### Scenario: LLM failure mid-stream emits terminal error SSE event
- **WHEN** the LLM provider fails or times out after the `sources` SSE event has been sent
- **THEN** the API MUST emit a terminal `error` SSE event carrying the unified `Error` schema (`MODEL_UNAVAILABLE`) before closing the stream

### Requirement: Pre-stream dependency failure mapping
When Qdrant, the embedding provider, or the LLM provider is unavailable before streaming starts, `POST /api/v1/query` SHALL return `503 Service Unavailable` with the appropriate contract `ErrorCode`.

#### Scenario: Vector store or model provider unreachable before streaming
- **WHEN** Qdrant or the configured embedding/LLM provider fails before SSE headers are sent
- **THEN** the API MUST respond with `503 Service Unavailable` carrying `VECTOR_STORE_UNAVAILABLE`, `EMBEDDING_FAILED`, or `MODEL_UNAVAILABLE`

### Requirement: Live LLM and reranker health probes
When an LLM provider and/or reranker provider is configured, `GET /api/v1/health` SHALL probe them live and report `ok` or `unavailable` (failing to `503 unhealthy` when a configured core LLM is unreachable, while treating an optional disabled or degraded reranker as non-fatal `200 degraded`).

#### Scenario: All core and inference dependencies configured and healthy
- **WHEN** PostgreSQL, Valkey, S3, Qdrant, embeddings, LLM, and reranker are all configured and reachable
- **THEN** `GET /api/v1/health` MUST return `200 OK` with overall `status: "ok"` and all seven dependencies reporting `status: "ok"`
