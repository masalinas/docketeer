# rag-chat-and-citations-ui Specification

## Purpose

Defines the interactive multi-turn streaming RAG chat workspace, collection and document-subset scoping, incremental SSE token rendering with stop control, verifiable `SourceCitation` inspection, and graceful error presentation.

## Requirements

### Requirement: Scoped multi-turn streaming RAG chat
The chat workspace SHALL submit questions to `POST /api/v1/query` with `stream: true`, `collection_id` set to the active collection, optional `document_ids` matching the user's selected documents, configurable `top_k`, and bounded conversation `history` from prior turns in the current session.

#### Scenario: Streaming retrieved sources and incremental answer tokens
- **WHEN** a user submits a question and the backend streams `sources`, multiple `token` events, and a terminal `done` event
- **THEN** the chat view MUST display the retrieved source citations as soon as `sources` arrives, append each `token.delta` incrementally into the assistant message, and render completion metadata (`model`, `latency_ms`) once `done` arrives

#### Scenario: Stopping an active response stream
- **WHEN** a user clicks the Stop button while tokens are streaming
- **THEN** the UI MUST abort the underlying HTTP request immediately, preserve all tokens already rendered, and re-enable the message composer

### Requirement: Verifiable SourceCitation cards and inspector
Every assistant message with supporting sources SHALL render clickable numbered citation badges (`[1]`, `[2]`, ...) and citation cards displaying `filename`, optional `page_number`, optional `section`, relevance `score`, and the grounded `excerpt` so users can verify every claim.

#### Scenario: Inspecting a cited source excerpt
- **WHEN** a user clicks a citation badge or source card on an assistant answer
- **THEN** the UI MUST highlight or expand that source showing its full `excerpt`, `filename`, `page_number`, `section`, `chunk_index`, and relevance `score`

### Requirement: Structured pre-stream and mid-stream error presentation
The chat workspace SHALL surface backend contract `Error` envelopes clearly both when `POST /api/v1/query` fails before streaming (e.g., `404`, `429`, `503`) and when an `error` SSE event arrives mid-stream, preserving any partial tokens already received.

#### Scenario: Handling a mid-stream LLM error event
- **WHEN** the backend emits an `error` SSE event after streaming partial tokens
- **THEN** the assistant message MUST retain the partial tokens received so far and display an inline error banner with the contract error code and message
