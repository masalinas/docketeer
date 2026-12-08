# ingestion-storage Specification

## Purpose

Defines durable document metadata persistence, default collection seeding, collection-scoped SHA-256 deduplication, S3-compatible blob persistence, and coordinated cross-store document deletion.

## Requirements

### Requirement: Built-in default collection availability
The backend SHALL ensure the built-in `"default"` collection exists automatically upon schema initialization and SHALL prevent duplicate creation of existing collection identifiers.

#### Scenario: Listing collections after initial startup
- **WHEN** the service initializes against an empty database and a client requests `GET /api/v1/collections`
- **THEN** the response MUST include the `"default"` collection with accurate `document_count`

#### Scenario: Creating a collection with an already-taken identifier
- **WHEN** a client sends `POST /api/v1/collections` with an existing `collection_id` (including `"default"`)
- **THEN** the service MUST reject the request with `409 Conflict` and `ErrorCode.COLLECTION_ALREADY_EXISTS`

### Requirement: Durable S3-compatible raw blob storage
For every newly accepted document, the backend SHALL persist the raw uploaded file bytes in S3-compatible object storage under a deterministic key scoped by `collection_id` and `document_id` before publishing the ingestion job.

#### Scenario: Persisting a newly uploaded file
- **WHEN** a new non-duplicate document passes validation during `POST /api/v1/documents`
- **THEN** the raw file bytes MUST be stored in object storage under `raw/{collection_id}/{document_id}/{filename}` and the document metadata row MUST record its object key, `content_type`, `file_size_bytes`, and `sha256`

#### Scenario: Object storage unreachable during upload
- **WHEN** object storage fails or is unreachable while uploading a document
- **THEN** no orphaned queued metadata record or parse queue job SHALL be committed and the API MUST return `503 Service Unavailable` with `ErrorCode.INTERNAL_ERROR` or `ErrorCode.VECTOR_STORE_UNAVAILABLE` / service error envelope

### Requirement: Collection-scoped SHA-256 deduplication
The backend SHALL deduplicate uploads by `(collection_id, sha256)` against existing non-`failed` documents in that collection, allowing identical content across different collections or after a previous `failed` ingestion.

#### Scenario: Re-uploading identical content in the same collection
- **WHEN** a client uploads a file whose SHA-256 matches an existing document with status other than `failed` in the same `collection_id`
- **THEN** the backend MUST NOT store a duplicate blob or enqueue a new parse job, and MUST return the existing `document_id`, its current `status`, and `deduplicated: true`

#### Scenario: Uploading identical content to a different collection or retrying after failure
- **WHEN** a client uploads a file whose SHA-256 matches only a document in another collection or a previously `failed` document in the same collection
- **THEN** the backend MUST create a new `document_id`, persist its blob, enqueue a parse job, and return `status: "queued"` with `deduplicated: false`

### Requirement: Cursor-paginated document listing with consistent ordering
The backend SHALL return documents ordered by newest creation timestamp descending with deterministic tie-breaking by `document_id`, supporting opaque cursor pagination and optional filtering by `collection_id` and `status`.

#### Scenario: Iterating across multiple pages without duplicates or skips
- **WHEN** a client paginates `GET /api/v1/documents?limit=2` using the returned `next_cursor` until `has_more` is `false`
- **THEN** every matching document MUST appear at most once in newest-first order and the final page MUST return `next_cursor: null` and `has_more: false`

#### Scenario: Supplying a malformed pagination cursor
- **WHEN** a client passes an invalid or corrupted `cursor` query parameter
- **THEN** the API MUST respond with `400 Bad Request` and `ErrorCode.INVALID_CURSOR`

### Requirement: Coordinated cross-store document deletion
When a client deletes a document via `DELETE /api/v1/documents/{document_id}`, the backend SHALL remove its raw and parsed objects from object storage, invoke vector store cleanup for its `document_id`, and delete its metadata record before returning `204 No Content`.

#### Scenario: Deleting an existing document across all stores
- **WHEN** a client sends `DELETE /api/v1/documents/{document_id}` for an existing document
- **THEN** all objects under `raw/{collection_id}/{document_id}/` and `parsed/{document_id}/` MUST be deleted from object storage, vector cleanup MUST be invoked for `document_id`, the metadata row MUST be removed, and the API MUST return `204 No Content`

#### Scenario: Deleting a non-existent document
- **WHEN** a client sends `DELETE /api/v1/documents/{document_id}` for an unknown identifier
- **THEN** the API MUST return `404 Not Found` with `ErrorCode.DOCUMENT_NOT_FOUND`
