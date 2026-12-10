# rag-query-api Specification

## Purpose

Defines the HTTP API contract for executing Retrieval-Augmented Generation (RAG) queries with collection and document scoping, conversation history, dual JSON and SSE streaming responses, and verifiable source citations.

## Requirements

### Requirement: RAG query request schema and scoping parameters
The API SHALL expose `POST /api/v1/query` accepting a JSON request body containing required `query`, optional `collection_id` (defaulting to `"default"`), optional `chat_id` (UUID or `null`, defaulting to `null`), optional `document_ids` array, optional `top_k` integer, optional `stream` boolean (defaulting to `true`), and optional `history` conversation turns (`role`, `content`).

#### Scenario: Submitting a scoped query with conversation history
- **WHEN** a client sends `POST /api/v1/query` with `query`, `collection_id`, optional `document_ids`, `top_k`, and bounded `history` turns (without `chat_id`)
- **THEN** the contract MUST validate request fields against documented `x-limits` bounds (such as max query length, max `top_k`, max `document_ids`, and max `history` turns) and execute statelessly as before

#### Scenario: Submitting a query attached to a persisted chat
- **WHEN** a client sends `POST /api/v1/query` with a valid `chat_id` belonging to `collection_id`
- **THEN** the contract MUST accept `chat_id`, validate that the chat exists within `collection_id`, and allow the server to persist the resulting user and assistant turns inside that chat

#### Scenario: Submitting an empty query or out-of-range parameters
- **WHEN** a client sends an empty `query`, exceeds max query length, supplies invalid `history` roles, or passes an out-of-range `top_k`
- **THEN** the contract MUST define `400 Bad Request` / `422 Unprocessable Entity` error responses using the unified `Error` schema

#### Scenario: Querying a non-existent collection
- **WHEN** a client sends `POST /api/v1/query` referencing a `collection_id` that does not exist
- **THEN** the contract MUST define a `404 Not Found` error response using the unified `Error` schema with `COLLECTION_NOT_FOUND`

#### Scenario: Querying a non-existent or mismatched chat
- **WHEN** a client sends `POST /api/v1/query` referencing a `chat_id` that does not exist or does not belong to `collection_id`
- **THEN** the contract MUST define a `404 Not Found` error response using the unified `Error` schema with `CHAT_NOT_FOUND`

### Requirement: Synchronous JSON response mode
When `stream` is `false`, `POST /api/v1/query` SHALL return `200 OK` with `application/json` containing `query_id`, `answer`, `sources` (array of `SourceCitation`), `model`, and `usage` / timing metadata.

#### Scenario: Executing a non-streaming RAG query
- **WHEN** a client sends `POST /api/v1/query` with `stream: false`
- **THEN** the contract MUST define a `200 OK` `application/json` response referencing a reusable `QueryResponse` schema with `query_id`, `answer`, `sources`, `model`, and latency/token metadata

### Requirement: Streaming SSE response mode
When `stream` is `true` (default), `POST /api/v1/query` SHALL return `200 OK` with `text/event-stream` emitting structured SSE events in lifecycle order: `sources`, zero or more `token` events, and terminal `done` or `error` events.

#### Scenario: Streaming retrieved citations and generated tokens
- **WHEN** a client sends `POST /api/v1/query` with `stream: true`
- **THEN** the contract MUST define reusable schemas for `sources` (array of `SourceCitation` plus `query_id`), `token` (`delta`, `index`), `done` (`query_id`, `finish_reason`, `model`, `usage`), and `error` (referencing `Error`)

#### Scenario: Handling downstream failure after SSE stream begins
- **WHEN** the LLM provider fails or times out after the `200 OK` SSE headers have been sent
- **THEN** the contract MUST document emission of a terminal `error` SSE event carrying the unified `Error` schema rather than closing silently

### Requirement: Verifiable SourceCitation schema
The contract SHALL define a reusable `SourceCitation` schema containing `document_id`, `filename`, `page_number` (nullable), `section` (nullable), `excerpt`, `score`, and `chunk_index` so clients can display grounded evidence.

#### Scenario: Inspecting citations in JSON or SSE responses
- **WHEN** a RAG response returns supporting chunks in either `application/json` or the SSE `sources` event
- **THEN** each item MUST reference `#/components/schemas/SourceCitation` with realistic example values

### Requirement: Downstream availability and rate-limit error mapping
`POST /api/v1/query` SHALL define explicit `429 Too Many Requests`, `500 Internal Server Error`, and `503 Service Unavailable` responses using reusable `components/responses` entries when rate limits are exceeded or vector/model backends are unavailable.

#### Scenario: Model or vector store is unavailable during query
- **WHEN** Qdrant, the embedding provider, the reranker, or the LLM provider cannot be reached before streaming begins
- **THEN** the contract MUST define a `503 Service Unavailable` response using the unified `Error` schema and an appropriate `ErrorCode`
