# documents-api Specification

## Purpose

Defines the HTTP API contract for uploading, deduplicating, listing, inspecting, polling, and deleting documents throughout their asynchronous ingestion lifecycle.

## Requirements

### Requirement: Document processing lifecycle enum
The contract SHALL define a reusable `DocumentStatus` enum with the exact states `queued`, `parsing`, `chunking`, `embedding`, `indexing`, `ready`, and `failed`.

#### Scenario: Inspecting lifecycle state transitions
- **WHEN** any document response, status response, filter parameter, or pipeline event references a document status
- **THEN** it MUST reference the shared `DocumentStatus` enum containing `queued | parsing | chunking | embedding | indexing | ready | failed`

### Requirement: Multipart batch document upload and supported formats
The API SHALL expose `POST /api/v1/documents` accepting `multipart/form-data` with `files[]` (1 to N files) and optional `collection_id` (defaulting to `"default"`), supporting `pdf`, `docx`, `pptx`, `txt`, `md`, `png`, and `jpg` files, and returning `202 Accepted` with a list of items containing `{document_id, filename, collection_id, status, deduplicated}`.

#### Scenario: Uploading one or more supported files
- **WHEN** a client submits `POST /api/v1/documents` with 1..N files in supported formats and an optional `collection_id`
- **THEN** the contract MUST define a `202 Accepted` JSON response containing an array of accepted document entries with `document_id`, `filename`, `collection_id`, `status`, and `deduplicated`

#### Scenario: Uploading an unsupported format or oversized file
- **WHEN** a client uploads a file whose media type or extension is outside `pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`, or exceeds configured size/batch limits
- **THEN** the contract MUST define `415 Unsupported Media Type` and `413 Payload Too Large` error responses using the unified `Error` schema

#### Scenario: Uploading to a non-existent collection
- **WHEN** a client specifies a `collection_id` that does not exist
- **THEN** the contract MUST define a `404 Not Found` error response using the unified `Error` schema

### Requirement: SHA-256 content deduplication semantics
The upload contract SHALL explicitly document SHA-256 deduplication scoped to the target collection so that uploading an identical file already present in that collection returns the existing `document_id` and current `status` with `deduplicated: true` without re-ingesting.

#### Scenario: Re-uploading an already indexed file in the same collection
- **WHEN** a file's SHA-256 digest matches an existing non-failed document in the same `collection_id`
- **THEN** the `202 Accepted` entry for that file MUST return the existing `document_id`, its current `status`, and `deduplicated: true`

#### Scenario: Uploading a new unique file
- **WHEN** a file's SHA-256 digest does not match any existing document in the target `collection_id`
- **THEN** the `202 Accepted` entry for that file MUST return a newly assigned `document_id`, `status: "queued"`, and `deduplicated: false`

### Requirement: Cursor-paginated document listing with filters
The API SHALL expose `GET /api/v1/documents` supporting opaque cursor pagination (`limit`, `cursor`) and optional filtering by `collection_id` and `status`.

#### Scenario: Paginating and filtering documents
- **WHEN** a client calls `GET /api/v1/documents` with optional `collection_id`, `status`, `limit`, and `cursor` query parameters
- **THEN** the contract MUST define a `200 OK` JSON response containing `items`, `next_cursor` (nullable), and `has_more`

#### Scenario: Invalid cursor or filter value
- **WHEN** a client supplies an invalid `cursor`, out-of-range `limit`, or unknown `status`
- **THEN** the contract MUST define `400 Bad Request` / `422 Unprocessable Entity` responses using the unified `Error` schema

### Requirement: Full document metadata retrieval
The API SHALL expose `GET /api/v1/documents/{document_id}` returning full document metadata including `document_id`, `collection_id`, `filename`, `content_type`, `file_size_bytes`, `sha256`, `status`, `page_count`, `chunk_count`, timestamps (`created_at`, `updated_at`, optional `completed_at`), and structured `error` details when `status` is `failed`.

#### Scenario: Retrieving a ready document
- **WHEN** a client requests `GET /api/v1/documents/{document_id}` for an indexed document
- **THEN** the contract MUST define a `200 OK` response containing populated `page_count`, `chunk_count`, `sha256`, timestamps, `status: "ready"`, and `error: null`

#### Scenario: Retrieving a failed document
- **WHEN** a client requests `GET /api/v1/documents/{document_id}` for a document whose `status` is `failed`
- **THEN** the `200 OK` response MUST include a populated `error` object explaining the ingestion failure

#### Scenario: Retrieving an unknown document
- **WHEN** a client requests `GET /api/v1/documents/{document_id}` for a non-existent `document_id`
- **THEN** the contract MUST define a `404 Not Found` response using the unified `Error` schema

### Requirement: Lightweight document status polling endpoint
The API SHALL expose `GET /api/v1/documents/{document_id}/status` as a lightweight fallback polling endpoint returning current processing state and an optional `Retry-After` response header while ingestion is in progress.

#### Scenario: Polling an in-progress document
- **WHEN** a client calls `GET /api/v1/documents/{document_id}/status` while `status` is non-terminal (`queued`, `parsing`, `chunking`, `embedding`, or `indexing`)
- **THEN** the contract MUST define a `200 OK` response with minimal status fields (`document_id`, `status`, optional `progress`, `updated_at`, and `error`) and an optional `Retry-After` header indicating recommended poll interval in seconds

#### Scenario: Polling a terminal document
- **WHEN** a client calls `GET /api/v1/documents/{document_id}/status` after the document reaches `ready` or `failed`
- **THEN** the `200 OK` response MUST return the terminal `status` (and `error` if `failed`) without requiring further polling

### Requirement: Clean cross-store document deletion
The API SHALL expose `DELETE /api/v1/documents/{document_id}` returning `204 No Content` and documenting clean deletion across SeaweedFS (S3), PostgreSQL, and Qdrant.

#### Scenario: Deleting an existing document
- **WHEN** a client sends `DELETE /api/v1/documents/{document_id}` for an existing document
- **THEN** the contract MUST define a `204 No Content` response with an empty body and document removal of stored blobs (S3), metadata (PostgreSQL), and vector chunks (Qdrant)

#### Scenario: Deleting a non-existent document
- **WHEN** a client sends `DELETE /api/v1/documents/{document_id}` for an unknown `document_id`
- **THEN** the contract MUST define a `404 Not Found` response using the unified `Error` schema
