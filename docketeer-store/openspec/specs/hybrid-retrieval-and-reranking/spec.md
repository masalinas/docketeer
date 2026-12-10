# hybrid-retrieval-and-reranking Specification

## Purpose

Defines hybrid dense and sparse BM25 chunk retrieval with server-side Reciprocal Rank Fusion (RRF), strict collection and document scoping, and pluggable reranking over candidate chunks.

## Requirements

### Requirement: Hybrid dense and sparse BM25 retrieval with RRF fusion
The retrieval layer SHALL embed the incoming query into both a dense semantic vector and a local CPU sparse BM25 vector using the same configured sparse encoder vocabulary as ingestion, executing a fused hybrid search across both vector spaces against the active vector index without silently falling back to an incompatible sparse encoder.

#### Scenario: Retrieving relevant chunks via dense and lexical fusion
- **WHEN** a user submits a query matching both semantic concepts and exact domain terms or section titles
- **THEN** the vector store MUST execute dense and sparse candidate prefetches fused with Reciprocal Rank Fusion (RRF) and return ranked candidate chunks with provenance metadata

#### Scenario: Enforcing sparse encoder parity at query time
- **WHEN** the API service is configured with `SPARSE_ENCODER=fastembed` and encodes a user query
- **THEN** it MUST encode the query using `fastembed` (`Qdrant/bm25`) matching `worker-embed` rather than silently falling back to `hash_bm25`

### Requirement: Strict collection and optional document scoping
Every vector retrieval query SHALL enforce a mandatory payload filter on `collection_id` and, when `document_ids` is provided, restrict candidates exclusively to those document identifiers.

#### Scenario: Isolating results to the target collection
- **WHEN** chunks exist in both `"legal"` and `"finance"` collections and a query targets `collection_id: "legal"`
- **THEN** retrieval MUST return only chunks belonging to `"legal"` and MUST NOT leak chunks from `"finance"`

#### Scenario: Filtering retrieval to a subset of documents
- **WHEN** a query specifies `document_ids` containing one or more document UUIDs within the collection
- **THEN** retrieval MUST return only chunks whose `document_id` matches the requested subset

### Requirement: Pluggable reranking with safe CPU fallback
The system SHALL support reranking over-fetched hybrid candidates down to `top_k` via a pluggable reranker provider supporting local CPU ONNX reranking (with configurable model and persistent cache directory), remote HTTP rerankers, and a disabled passthrough mode.

#### Scenario: Reranking over-fetched candidates down to top_k
- **WHEN** hybrid retrieval returns more candidates than `top_k` and a reranker provider is enabled
- **THEN** the reranker MUST score candidates against the query and return at most `top_k` results ordered by descending relevance score

#### Scenario: Persisting local CPU reranker weights across container restarts
- **WHEN** the local CPU `flashrank` reranker is configured with a cache directory and multilingual model (such as `ms-marco-MultiBERT-L-12`)
- **THEN** the reranker MUST load and cache its ONNX model files inside the configured cache directory and score cross-lingual query/candidate pairs without re-downloading on restart

#### Scenario: Operating with reranker disabled in lightweight CPU mode
- **WHEN** the reranker provider is configured as disabled
- **THEN** the system MUST preserve the fused RRF ranking truncated to `top_k` without failing the query
