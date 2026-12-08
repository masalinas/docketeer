# parse-worker-runtime Specification

## Purpose

Defines the horizontally scalable Redis Streams consumer-group runtime for `worker-parse`, covering job leasing, orphan recovery, transient retries, permanent dead-letter routing, idempotency, and graceful shutdown.

## Requirements

### Requirement: Horizontally scalable consumer group ingestion
The parse worker SHALL consume jobs from `stream:parse` using consumer group `workers:parse` created idempotently on startup, with a unique consumer name per instance and bounded per-worker concurrency.

#### Scenario: Scaling multiple parse worker replicas in parallel
- **WHEN** two or more parse worker replicas run concurrently against `stream:parse`
- **THEN** each replica MUST register a distinct consumer name and distribute pending messages without processing the same message concurrently

### Requirement: At-least-once delivery with distributed lock and PEL lease renewal
A worker SHALL acquire an exclusive per-document lease before processing and renew both the lock TTL and the stream Pending Entry List (PEL) idle timer while parsing runs, acknowledging (`XACK`) only after parsed artifacts and downstream hand-off succeed.

#### Scenario: Long-running OCR job does not get reclaimed while active
- **WHEN** a parse job takes longer than the orphan claim idle window while its worker remains healthy
- **THEN** periodic lease and PEL idle renewal MUST prevent other workers from reclaiming or duplicating execution of that document

#### Scenario: Duplicate lock contention skipped safely
- **WHEN** a second worker attempts to process a document whose distributed lock is actively held by another worker
- **THEN** the second worker MUST skip duplicate execution without acknowledging or corrupting document state

### Requirement: Idempotent redelivery and deleted document handling
If a redelivered parse message targets a document that has already progressed to `embedding`, `indexing`, or `ready`, or has been deleted, the worker SHALL acknowledge (`XACK`) the message without re-parsing.

#### Scenario: Redelivered message for already parsed document
- **WHEN** a message for a document already in `embedding`, `indexing`, or `ready` status is redelivered
- **THEN** the worker MUST acknowledge (`XACK`) the message immediately without overwriting stored artifacts or enqueuing duplicate embed jobs

#### Scenario: Message references a deleted document
- **WHEN** a queued document is deleted before a worker processes its `stream:parse` message
- **THEN** the worker MUST acknowledge (`XACK`) the message cleanly without looping or failing

### Requirement: Transient retry, permanent error classification, and dead-letter queue
The worker SHALL leave transient infrastructure errors unacknowledged for redelivery up to `MAX_ATTEMPTS`, and SHALL mark permanent parsing errors or exhausted retries as `failed` in PostgreSQL, publish a `document.status_changed` event, append a diagnostic entry to `stream:parse:dead`, and `XACK` the original message.

#### Scenario: Permanent parsing error routes directly to DLQ
- **WHEN** parsing fails with a permanent error (such as corrupt file, missing S3 object, or empty extracted text)
- **THEN** the worker MUST mark the document `failed` with the contract `ErrorCode`, publish a `failed` SSE event, append the error metadata to `stream:parse:dead`, and `XACK` the message on attempt 1

#### Scenario: Transient error retried then routed to DLQ when attempts exhaust
- **WHEN** a transient failure occurs during parsing and retry attempts exceed `MAX_ATTEMPTS`
- **THEN** prior attempts MUST remain unacknowledged for redelivery and the final exceeded attempt MUST mark the document `failed`, write to `stream:parse:dead`, and `XACK`

### Requirement: Orphan recovery via XAUTOCLAIM and graceful shutdown
The worker SHALL periodically reclaim idle orphan messages older than `CLAIM_IDLE_MS` via `XAUTOCLAIM`, maintain a local liveness heartbeat for container healthchecks, and drain in-flight jobs cleanly upon `SIGTERM` or `SIGINT`.

#### Scenario: Crashed worker's pending message is recovered by a healthy peer
- **WHEN** a worker crashes mid-job leaving a message pending longer than `CLAIM_IDLE_MS`
- **THEN** another worker's `XAUTOCLAIM` loop MUST reclaim the message and complete processing through the standard pipeline

#### Scenario: Graceful shutdown drains active jobs
- **WHEN** a parse worker receives `SIGTERM` or `SIGINT`
- **THEN** it MUST stop reading new messages, wait up to the shutdown grace period for in-flight jobs to finish, and close connections cleanly
