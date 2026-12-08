# pipeline-events-api Specification

## Purpose

Defines the Server-Sent Events (SSE) HTTP API contract for streaming real-time document ingestion status transitions, progress updates, and connection heartbeats to clients.

## Requirements

### Requirement: Real-time pipeline SSE stream endpoint
The API SHALL expose `GET /api/v1/events` returning `200 OK` with content type `text/event-stream` and an optional `collection_id` query parameter to filter emitted document events to a single collection.

#### Scenario: Subscribing to all pipeline events
- **WHEN** a client opens `GET /api/v1/events` without a `collection_id` query parameter
- **THEN** the contract MUST define a `200 OK` `text/event-stream` response streaming ingestion events across all collections

#### Scenario: Subscribing to events for a specific collection
- **WHEN** a client opens `GET /api/v1/events?collection_id=legal`
- **THEN** the contract MUST define a `200 OK` `text/event-stream` response scoped to documents belonging to the specified collection

#### Scenario: Subscribing to an unknown collection
- **WHEN** a client requests `GET /api/v1/events` with a `collection_id` that does not exist
- **THEN** the contract MUST define a `404 Not Found` JSON response using the unified `Error` schema

### Requirement: Structured SSE event types and payloads
The contract SHALL define reusable component schemas for all SSE event payloads emitted by `GET /api/v1/events`, specifically `document.status_changed`, `document.progress`, and `heartbeat`.

#### Scenario: Document transitions between lifecycle stages
- **WHEN** a document moves between stages in `DocumentStatus` (`queued`, `parsing`, `chunking`, `embedding`, `indexing`, `ready`, `failed`)
- **THEN** the `document.status_changed` event schema MUST include `event_id`, `timestamp`, `document_id`, `collection_id`, `previous_status` (nullable), `status` (referencing `DocumentStatus`), and optional `error` (referencing `Error`)

#### Scenario: Worker emits incremental stage progress
- **WHEN** a worker reports intermediate progress during a long-running stage such as OCR parsing or batch embedding
- **THEN** the `document.progress` event schema MUST include `event_id`, `timestamp`, `document_id`, `collection_id`, `stage` (referencing `DocumentStatus`), `processed_units`, `total_units`, and `percent` (`0` to `100`)

#### Scenario: Server sends periodic keepalive heartbeat
- **WHEN** no document events occur within the configured keepalive interval
- **THEN** the `heartbeat` event schema MUST include `timestamp` and `server_time_ms` to keep proxies and browsers connected without dropping the stream

### Requirement: SSE reconnection and proxy safety documentation
The contract SHALL document `Last-Event-ID` header handling and caching/buffering guidance (such as `Cache-Control: no-cache` and `X-Accel-Buffering: no`) alongside a documented fallback to `GET /api/v1/documents/{document_id}/status` when streams disconnect.

#### Scenario: Client reconnects after transient stream drop
- **WHEN** an SSE client reconnects to `GET /api/v1/events`
- **THEN** the contract MUST define the optional `Last-Event-ID` request header and document best-effort replay or REST snapshot reconciliation semantics
