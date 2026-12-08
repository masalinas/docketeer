# embed-worker-runtime Specification

## Purpose

Defines the horizontally scalable Pool 2 Redis Streams worker runtime (`worker-embed`) consuming `stream:embed`, generating dense and sparse vectors from S3 chunks, indexing into Qdrant, updating PostgreSQL/SSE to `ready`, and reporting live embedding/Qdrant health.

## Requirements

### Requirement: Horizontally scalable embed worker consumer group
`worker-embed` SHALL consume jobs from `stream:embed` using consumer group `workers:embed` with distributed per-document lock leasing (`doc:lock:embed:{document_id}`), PEL idle renewal, `XAUTOCLAIM` orphan recovery, bounded concurrency, local liveness heartbeat, and graceful `SIGTERM`/`SIGINT` drain.

#### Scenario: Scaling embed workers without duplicate processing
- **WHEN** multiple `worker-embed` replicas consume `stream:embed` concurrently
- **THEN** each replica MUST use a unique consumer name and coordinate via consumer group delivery and per-document locks without double-indexing the same document

### Requirement: End-to-end embedding and indexing lifecycle transitions
For each `stream:embed` job, the worker SHALL load `parsed/{document_id}/chunks.jsonl` from S3, embed chunks in micro-batches emitting `document.progress` SSE events, transition the document through `embedding` -> `indexing` -> `ready` in PostgreSQL, publish `document.status_changed` events, and `XACK` only after indexing and DB completion succeed.

#### Scenario: Indexing chunks through to ready status
- **WHEN** `worker-embed` processes a valid `stream:embed` job whose `chunks.jsonl` contains N chunks
- **THEN** Qdrant MUST contain N hybrid points tagged with `document_id` and `collection_id`, PostgreSQL MUST update `status: "ready"`, `progress: 100.0`, and `completed_at`, SSE subscribers MUST receive `indexing` and `ready` status events plus progress updates, and the message MUST be `XACK`ed

### Requirement: Idempotent redelivery, deleted documents, and DLQ routing
`worker-embed` SHALL immediately `XACK` messages for deleted or already-`ready` documents, leave transient embedding or vector-store failures unacknowledged for retry up to `MAX_ATTEMPTS`, and route permanent failures or exhausted retries to `failed` in PostgreSQL, `failed` SSE event, `stream:embed:dead`, and `XACK`.

#### Scenario: Redelivered message for already ready document
- **WHEN** a `stream:embed` message arrives for a document already in `ready` status
- **THEN** the worker MUST `XACK` immediately without calling the embedding provider or overwriting Qdrant points

#### Scenario: Missing chunks artifact or permanent embedding failure routes to DLQ
- **WHEN** `parsed/{document_id}/chunks.jsonl` is missing from S3 or the embedding provider raises a permanent `EMBEDDING_FAILED` error
- **THEN** the worker MUST mark the document `failed`, emit a `failed` SSE event, append diagnostics to `stream:embed:dead`, and `XACK` on attempt 1

#### Scenario: Transient embedding failure retries up to MAX_ATTEMPTS
- **WHEN** the embedding server or Qdrant times out transiently
- **THEN** attempts below `MAX_ATTEMPTS` MUST remain unacknowledged for redelivery and exceeding `MAX_ATTEMPTS` MUST mark the document `failed`, write to `stream:embed:dead`, and `XACK`

### Requirement: Live Qdrant and embeddings health reporting
When `QDRANT_URL` and/or `EMBEDDING_BASE_URL` are configured, `GET /api/v1/health` SHALL probe them live and report `ok` or `unavailable` (failing to `503 unhealthy` when a configured core dependency is unreachable), while reporting unconfigured providers as `disabled`.

#### Scenario: Reporting live Qdrant and embedding provider readiness
- **WHEN** `QDRANT_URL` and `EMBEDDING_BASE_URL` are configured and reachable
- **THEN** `GET /api/v1/health` MUST report `qdrant.status: "ok"` and `embeddings.status: "ok"` with observed `latency_ms`
