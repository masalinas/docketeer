# chats-api Specification

## Purpose

Defines the persistent multi-thread chat management HTTP API (`/api/v1/chats`) and relational storage behavior for listing, creating, retrieving, renaming, and deleting collection-scoped RAG conversations and their full message histories.

## ADDED Requirements

### Requirement: Collection-scoped chat listing and creation
The API SHALL expose `GET /api/v1/chats` (with optional `collection_id` defaulting to `"default"`, ordered by most recently updated first) and `POST /api/v1/chats` (accepting optional `collection_id` defaulting to `"default"` and optional `title`) returning `ChatSummary` records (`chat_id`, `collection_id`, `title`, `message_count`, `created_at`, `updated_at`).

#### Scenario: Listing persisted chats for the active collection
- **WHEN** a client sends `GET /api/v1/chats?collection_id=default`
- **THEN** the API MUST return `200 OK` with `items` containing only chats belonging to `"default"` ordered by `updated_at` descending (tie-broken deterministically by `chat_id`)

#### Scenario: Listing chats for a non-existent collection
- **WHEN** a client sends `GET /api/v1/chats?collection_id=unknown`
- **THEN** the API MUST return `404 Not Found` using the unified `Error` envelope with `code: "COLLECTION_NOT_FOUND"`

#### Scenario: Creating a new persisted chat
- **WHEN** a client sends `POST /api/v1/chats` with `collection_id: "default"` and optional `title`
- **THEN** the API MUST persist a new chat record in PostgreSQL and return `201 Created` with its generated `chat_id`, `collection_id`, resolved `title` (defaulting to `"New chat"` when omitted or blank), `message_count: 0`, and timestamps

#### Scenario: Creating a chat in a non-existent collection
- **WHEN** a client sends `POST /api/v1/chats` referencing a `collection_id` that does not exist
- **THEN** the API MUST return `404 Not Found` with `code: "COLLECTION_NOT_FOUND"`

### Requirement: Full chat thread retrieval with citations and metadata
The API SHALL expose `GET /api/v1/chats/{chat_id}` returning `200 OK` with `ChatDetail`, including chat metadata and all persisted messages ordered chronologically (`created_at ASC, sequence ASC`), each preserving `message_id`, `role`, `content`, `sources` (`SourceCitation[]`), `model`, `usage`, `error`, and `created_at`.

#### Scenario: Retrieving a persisted chat thread to resume conversation
- **WHEN** a client sends `GET /api/v1/chats/{chat_id}` for an existing chat with multiple prior turns
- **THEN** the API MUST return `200 OK` with the chat metadata and the complete ordered `messages` array including each assistant message's stored `sources`, `model`, `usage`, and optional `error`

#### Scenario: Retrieving a non-existent chat
- **WHEN** a client sends `GET /api/v1/chats/{chat_id}` for an unknown UUID
- **THEN** the API MUST return `404 Not Found` with `code: "CHAT_NOT_FOUND"`

### Requirement: Chat renaming
The API SHALL expose `PATCH /api/v1/chats/{chat_id}` accepting `{ "title": "<string>" }` (trimmed non-empty string bounded by `x-limits.chats.max_title_length`), persisting the updated title, refreshing `updated_at`, and returning `200 OK` with the updated `ChatSummary`.

#### Scenario: Renaming an existing chat
- **WHEN** a client sends `PATCH /api/v1/chats/{chat_id}` with a valid non-empty `title`
- **THEN** the API MUST persist the trimmed `title`, mark the chat title as user-customized, and return `200 OK` with the updated `ChatSummary`

#### Scenario: Rejecting an empty or oversized chat title
- **WHEN** a client sends `PATCH /api/v1/chats/{chat_id}` with a whitespace-only title or a title exceeding `x-limits.chats.max_title_length`
- **THEN** the API MUST return `422 Unprocessable Entity` using the unified `Error` schema

#### Scenario: Renaming a non-existent chat
- **WHEN** a client sends `PATCH /api/v1/chats/{chat_id}` for an unknown `chat_id`
- **THEN** the API MUST return `404 Not Found` with `code: "CHAT_NOT_FOUND"`

### Requirement: Cascading chat deletion
The API SHALL expose `DELETE /api/v1/chats/{chat_id}` that removes the chat record and all associated messages atomically from PostgreSQL and returns `204 No Content`.

#### Scenario: Deleting an existing chat and its messages
- **WHEN** a client sends `DELETE /api/v1/chats/{chat_id}` for an existing chat
- **THEN** the API MUST delete the chat and cascade-delete all its rows in `chat_messages`, returning `204 No Content`, and subsequent `GET /api/v1/chats/{chat_id}` calls MUST return `404 CHAT_NOT_FOUND`

#### Scenario: Deleting a non-existent chat
- **WHEN** a client sends `DELETE /api/v1/chats/{chat_id}` for an unknown `chat_id`
- **THEN** the API MUST return `404 Not Found` with `code: "CHAT_NOT_FOUND"`
