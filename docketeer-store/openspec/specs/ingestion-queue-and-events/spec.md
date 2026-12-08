# ingestion-queue-and-events Specification

## Purpose

Defines asynchronous parse-job enqueueing onto durable message streams and real-time Server-Sent Events (SSE) distribution for document lifecycle transitions, progress updates, and keepalive heartbeats.

## Requirements

### Requirement: Durable parse job enqueueing on document upload
For every newly queued non-duplicate document, the backend SHALL append a job message to the parse ingestion stream (`stream:parse`) containing `document_id`, `collection_id`, `s3_key`, `filename`, `content_type`, and `sha256` after persisting the raw blob and metadata record.

#### Scenario: Newly uploaded document enqueues a parse job
- **WHEN** `POST /api/v1/documents` accepts a non-duplicate file
- **THEN** exactly one message MUST be appended to `stream:parse` with `document_id`, `collection_id`, `s3_key`, `filename`, `content_type`, and `sha256`

#### Scenario: Deduplicated upload does not enqueue duplicate work
- **WHEN** `POST /api/v1/documents` detects a collection-scoped SHA-256 duplicate
- **THEN** zero messages SHALL be appended to `stream:parse` for that file

### Requirement: Initial queued lifecycle event publication
Whenever a new document enters `queued` status, the backend SHALL publish a `document.status_changed` event (`previous_status: null`, `status: "queued"`) to the real-time event bus and append it to the bounded replay history.

#### Scenario: Live subscriber receives queued notification upon upload
- **WHEN** a client is connected to `GET /api/v1/events` and a new document is uploaded to a matching collection
- **THEN** the subscriber MUST receive an SSE `document.status_changed` event with `previous_status: null`, `status: "queued"`, `document_id`, `collection_id`, `event_id`, and `timestamp`

### Requirement: Real-time SSE event streaming with collection filtering and heartbeats
The backend SHALL serve `GET /api/v1/events` as `text/event-stream` with `Cache-Control: no-cache` and `X-Accel-Buffering: no`, emitting `document.status_changed`, `document.progress`, and periodic `heartbeat` events filtered by optional `collection_id`.

#### Scenario: Filtering SSE events by collection_id
- **WHEN** a client connects to `GET /api/v1/events?collection_id=legal` and events occur in both `legal` and `default`
- **THEN** the stream MUST deliver only events for `legal` plus periodic `heartbeat` events

#### Scenario: Connecting to SSE with a non-existent collection_id
- **WHEN** a client calls `GET /api/v1/events?collection_id=missing`
- **THEN** the API MUST reject the connection before streaming with `404 Not Found` and `ErrorCode.COLLECTION_NOT_FOUND`

#### Scenario: Periodic keepalive heartbeat on idle stream
- **WHEN** no document events occur during the configured heartbeat interval
- **THEN** the stream MUST emit a `heartbeat` SSE event containing `timestamp` and `server_time_ms`

### Requirement: Best-effort SSE replay via Last-Event-ID
When a client reconnects to `GET /api/v1/events` supplying a `Last-Event-ID` header, the backend SHALL replay matching events newer than that identifier from the bounded replay buffer before continuing live delivery.

#### Scenario: Reconnecting client recovers missed events
- **WHEN** a client disconnects, new `document.status_changed` events are published within buffer capacity, and the client reconnects with `Last-Event-ID`
- **THEN** the stream MUST replay the missed events matching its optional `collection_id` filter in chronological order before streaming subsequent live events
