# hybrid-retrieval-and-reranking Specification

## Purpose

Defines hybrid dense and sparse BM25 chunk retrieval with server-side Reciprocal Rank Fusion (RRF), strict collection and document scoping, and pluggable reranking over candidate chunks.

## Requirements

### Requirement: Hybrid dense and sparse BM25 retrieval with RRF fusion
The retrieval layer SHALL embed the incoming query into both a dense semantic vector and a local CPU sparse BM25 vector, executing a fused hybrid search across both vector spaces against the active vector index.

#### Scenario: Retrieving relevant chunks via dense and lexical fusion
- **WHEN** a user submits a query matching both semantic concepts and exact domain terms
- **THEN** the vector store MUST execute dense and sparse candidate prefetches fused with Reciprocal Rank Fusion (RRF) and return ranked candidate chunks with provenance metadata

### Requirement: Strict collection and optional document scoping
Every vector retrieval query SHALL enforce a mandatory payload filter on `collection_id` and, when `document_ids` is provided, restrict candidates exclusively to those document identifiers.

#### Scenario: Isolating results to the target collection
- **WHEN** chunks exist in both `"legal"` and `"finance"` collections and a query targets `collection_id: "legal"`
- **THEN** retrieval MUST return only chunks belonging to `"legal"` and MUST NOT leak chunks from `"finance"`

#### Scenario: Filtering retrieval to a subset of documents
- **WHEN** a query specifies `document_ids` containing one or more document UUIDs within the collection
- **THEN** retrieval MUST return only chunks whose `document_id` matches the requested subset

### Requirement: Pluggable reranking with safe CPU fallback
The system SHALL support reranking over-fetched hybrid candidates down to `top_k` via a pluggable reranker provider supporting local CPU ONNX reranking, remote HTTP rerankers, and a disabled passthrough mode.

#### Scenario: Reranking over-fetched candidates down to top_k
- **WHEN** hybrid retrieval returns more candidates than `top_k` and a reranker provider is enabled
- **THEN** the reranker MUST score candidates against the query and return at most `top_k` results ordered by descending relevance score

#### Scenario: Operating with reranker disabled in lightweight CPU mode
- **WHEN** the reranker provider is configured as disabled
- **THEN** the system MUST preserve the fused RRF ranking truncated to `top_k` without failing the query
