# Spec Delta

## MODIFIED Requirements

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
