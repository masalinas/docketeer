# embedding-and-vector-indexing Specification

## Purpose

Defines batched dense embedding generation, local CPU BM25 sparse vector encoding, model-versioned hybrid Qdrant collection provisioning, and atomic versioned document indexing.

## Requirements

### Requirement: Batched dense embedding provider with dimension validation
The embedding provider SHALL generate dense vectors in configurable batches with bounded concurrency, verifying that the returned vector count matches input texts and that every vector length matches the configured embedding dimension.

#### Scenario: Embedding a batch of contextualized chunks
- **WHEN** a batch of chunk texts is submitted to the embedding provider
- **THEN** the provider MUST return one dense float vector per input text in input order with exact length equal to the configured embedding dimension

#### Scenario: Detecting mismatched embedding dimension
- **WHEN** the upstream embedding server returns vectors whose dimension differs from the configured embedding dimension
- **THEN** the provider MUST raise a permanent `EMBEDDING_FAILED` error rather than corrupting the vector index

#### Scenario: Classifying upstream rate-limit or server outage
- **WHEN** the embedding server responds with HTTP 429, 5xx, or a connection timeout
- **THEN** the provider MUST classify the failure as transient so the worker can retry up to `MAX_ATTEMPTS`

### Requirement: Local CPU BM25 sparse vector encoding
The system SHALL encode chunk text into sparse lexical vectors (non-empty sorted unique token indices and float weights) locally on CPU without requiring GPU memory or external cloud services, incorporating section headings alongside chunk text when present and failing explicitly in runtime when `fastembed` is configured but unavailable rather than silently substituting an incompatible hash vocabulary.

#### Scenario: Generating sparse vectors for hybrid search
- **WHEN** a batch of chunk texts is passed to the sparse encoder
- **THEN** it MUST return one sparse vector per chunk containing aligned `indices` and `values` arrays suitable for Qdrant IDF sparse indexing

#### Scenario: Including section heading in sparse lexical indexing
- **WHEN** a parsed chunk has a non-empty `section` heading and `text` body during embedding ingestion
- **THEN** the sparse encoder MUST receive the section heading prefixed to the chunk text (`"{section}\n{text}"`) so lexical BM25 queries match section titles directly

#### Scenario: Failing explicitly when fastembed is configured in runtime without installation
- **WHEN** the sparse encoder is initialized in strict `fastembed` mode and the `fastembed` package cannot be imported
- **THEN** encoding MUST raise an explicit error instead of silently falling back to `hash_bm25`

### Requirement: Model-versioned hybrid Qdrant collection with active alias
The vector store SHALL provision a physical collection named after the active embedding model and dimension (`chunks_{model_slug}_{dim}`) with named `dense` (cosine) and `sparse` (IDF) vectors, optional `int8` scalar quantization, indexed payload fields (`collection_id`, `document_id`, `ingestion_version`), and an active alias (`chunks_active`) pointing to it, preserving any existing alias target unless explicit alias switching is enabled.

#### Scenario: Provisioning hybrid collection idempotently on first index
- **WHEN** `ensure_collection` runs against a fresh Qdrant instance
- **THEN** the physical collection MUST be created with named `dense` and `sparse` vectors, payload indexes for `collection_id`, `document_id`, and `ingestion_version`, and the active alias pointing to that collection

#### Scenario: Switching active alias explicitly on embedding model migration
- **WHEN** `ensure_collection` runs for a new physical collection `chunks_{new_model}_{new_dim}`, the active alias currently points to an older collection, and explicit alias switching (`QDRANT_AUTO_SWITCH_ALIAS=true`) is enabled
- **THEN** the vector store MUST atomically repoint the active alias to the new physical collection without deleting the older collection

### Requirement: Atomic versioned document upsert without stale chunks
When indexing a document's chunks, the vector store SHALL tag every upserted point with the run's `ingestion_version` and remove any prior points for the same `document_id` carrying a different `ingestion_version` after upsert succeeds.

#### Scenario: Re-indexing a document replaces stale chunk count cleanly
- **WHEN** a document previously indexed with 10 chunks is re-indexed with 6 chunks under a new `ingestion_version`
- **THEN** after upsert completes, Qdrant MUST retain only the 6 points from the new `ingestion_version` and delete all stale points from older versions
