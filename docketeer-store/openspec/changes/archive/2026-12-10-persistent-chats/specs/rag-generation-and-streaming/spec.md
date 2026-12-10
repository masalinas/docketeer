# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
