# rag-generation-and-streaming Specification

## Purpose

Defines grounded RAG answer generation with verifiable source citations, multi-turn conversation history, dual JSON and SSE streaming on `POST /api/v1/query`, and live LLM and reranker readiness probes on `GET /api/v1/health`.

## Requirements

### Requirement: Grounded answer generation with verifiable citations and history
The query service SHALL assemble a grounded prompt from the top retrieved chunks and bounded conversation `history` (falling back to the latest bounded persisted turns of `chat_id` when `chat_id` is supplied and `history` is omitted/empty), instruct the LLM to cite supporting chunks inline, and return verifiable `SourceCitation` entries (`document_id`, `filename`, `page_number`, `section`, `excerpt`, `score`, `chunk_index`).

#### Scenario: Synchronous RAG query returns grounded answer and citations
- **WHEN** a client sends `POST /api/v1/query` with `stream: false` for an existing collection containing indexed chunks
- **THEN** the API MUST return `200 OK` (`application/json`) containing `query_id`, a grounded `answer`, non-empty `sources` matching the retrieved chunks, the active `model`, and `usage` with `latency_ms`

#### Scenario: Querying an unknown collection returns 404
- **WHEN** a client sends `POST /api/v1/query` referencing a `collection_id` that does not exist
- **THEN** the API MUST return `404 Not Found` with error code `COLLECTION_NOT_FOUND` before invoking retrieval or generation

#### Scenario: Querying a non-existent or mismatched chat returns 404
- **WHEN** a client sends `POST /api/v1/query` referencing a `chat_id` that does not exist or does not belong to `collection_id`
- **THEN** the API MUST return `404 Not Found` with error code `CHAT_NOT_FOUND` before invoking retrieval or generation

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

### Requirement: Persistent chat turn storage during JSON and SSE execution
When `POST /api/v1/query` includes a valid `chat_id`, the query service SHALL persist both the user message and the resulting assistant message (including `content`, `sources`, `model`, `usage`, and optional `error`) into PostgreSQL, refresh the chat's `updated_at` timestamp, and auto-title an untitled chat from its first user prompt.

#### Scenario: Persisting a turn during synchronous JSON query
- **WHEN** a client sends `POST /api/v1/query` with `stream: false` and a valid `chat_id`
- **THEN** both the user turn and assistant turn (with `sources`, `model`, and `usage`) MUST be persisted in `chat_messages` and returned by subsequent `GET /api/v1/chats/{chat_id}` requests

#### Scenario: Persisting a turn during SSE streaming query
- **WHEN** a client sends `POST /api/v1/query` with `stream: true` and a valid `chat_id`, and the stream completes with `done`
- **THEN** the user message and the full accumulated assistant message (with `sources`, `model`, and `usage`) MUST be persisted in PostgreSQL and the chat's `updated_at` timestamp MUST be updated

#### Scenario: Auto-titling a new chat from its first user message
- **WHEN** the first query is executed against a chat whose title has not been customized by the user
- **THEN** the backend MUST automatically set the chat's `title` to a clean truncated summary of the first user prompt (bounded to `x-limits.chats.max_title_length`), without overwriting titles that the user explicitly set or renamed

#### Scenario: Preserving partial or failed assistant output on mid-stream error
- **WHEN** an SSE stream attached to a `chat_id` emits a mid-stream `error` event after partial tokens were streamed
- **THEN** the backend MUST persist the user message and an assistant message containing the partial `content`, retrieved `sources`, and structured `error` envelope so reloading the chat accurately reflects what happened
