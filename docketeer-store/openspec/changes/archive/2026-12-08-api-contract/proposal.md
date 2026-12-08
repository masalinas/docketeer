# Proposal

## Why

`docketeer` is built as a multirepo RAG platform (`docketeer-store`, `docketeer-backend`, `docketeer-frontend`) where the FastAPI backend and the React/TypeScript frontend (`openapi-typescript` generated client) must evolve independently without integration drift. Defining an authoritative OpenAPI 3.1 contract in `docketeer-store` first establishes a single source of truth for endpoints, schemas, streaming event payloads, error codes, and operational limits before any backend or frontend implementation begins.

## What Changes

- Introduce the OpenAPI 3.1 API specification at `contracts/openapi.yaml` under the `/api/v1` base path prefix.
- Define lightweight collection isolation endpoints (`GET /api/v1/collections`, `POST /api/v1/collections`) with a guaranteed `"default"` collection and no authentication in v1.
- Define document ingestion, lifecycle, listing, status polling, and deletion endpoints (`POST /api/v1/documents`, `GET /api/v1/documents`, `GET /api/v1/documents/{document_id}`, `GET /api/v1/documents/{document_id}/status`, `DELETE /api/v1/documents/{document_id}`) including supported formats (`pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`), SHA-256 deduplication semantics, cursor pagination, and the 7-state processing lifecycle (`queued | parsing | chunking | embedding | indexing | ready | failed`).
- Define the real-time ingestion SSE stream (`GET /api/v1/events`) with optional `collection_id` filtering and structured event payloads (`document.status_changed`, `document.progress`, `heartbeat`).
- Define the RAG retrieval and query endpoint (`POST /api/v1/query`) supporting synchronous `application/json` (`stream=false`) and `text/event-stream` SSE (`stream=true`: `sources`, `token`, `done`, `error`), conversation history, document scoping, and `SourceCitation` metadata.
- Define the system health endpoint (`GET /api/v1/health`) reporting liveness and dependency status across `postgres`, `redis`, `s3`, `qdrant`, `llm`, `embeddings`, and `reranker`.
- Standardize cross-cutting API conventions: reusable `Error` schema and `ErrorCode` enum across all 4xx/5xx responses, operational limits documented via `x-` extensions, reusable `components/schemas` and `components/responses`, realistic examples, and `operationId`/`tags` on every operation.
- **Out of scope**: Application code, FastAPI/React implementations, Dockerfiles, infrastructure manifests, and automated test suites. Only `contracts/openapi.yaml` is produced in this change.

## Capabilities

### New Capabilities
- `api-conventions`: Cross-cutting OpenAPI 3.1 contract rules including `/api/v1` prefix, unified `Error` schema and `ErrorCode` enum for 4xx/5xx responses, `x-` operational limit extensions, reusable components, realistic examples, `operationId`/`tags` coverage, Redocly OpenAPI 3.1 lintability, and `openapi-typescript` client-generation friendliness.
- `collections-api`: Collection discovery and creation endpoints (`GET /api/v1/collections`, `POST /api/v1/collections`) providing lightweight multi-tenant-free isolation in v1 with an always-available `"default"` collection.
- `documents-api`: Multipart document upload with format constraints and SHA-256 deduplication (`202 Accepted`), cursor-paginated listing and filtering, full document metadata retrieval, lightweight polling status with optional `Retry-After`, 7-stage ingestion lifecycle enum, and clean cross-store deletion (`204 No Content`).
- `pipeline-events-api`: Server-Sent Events stream (`GET /api/v1/events`) with optional `collection_id` filtering and structured payloads for `document.status_changed`, `document.progress`, and `heartbeat` events.
- `rag-query-api`: RAG query and retrieval contract (`POST /api/v1/query`) supporting dual JSON/SSE responses (`sources`, `token`, `done`, `error`), optional collection/document scoping, `top_k`, conversation `history`, and `SourceCitation` provenance.
- `system-health-api`: System liveness and dependency health reporting (`GET /api/v1/health`) covering `postgres`, `redis`, `s3`, `qdrant`, `llm`, `embeddings`, and `reranker`.

### Modified Capabilities
<!-- No existing capabilities are modified. -->

## Impact

- **Repository (`docketeer-store`)**: Adds `contracts/openapi.yaml` as the versioned OpenAPI 3.1 contract artifact.
- **Downstream consumers**:
  - `docketeer-backend`: FastAPI route signatures, Pydantic request/response models, SSE payload formats, and error envelopes must conform to `contracts/openapi.yaml`.
  - `docketeer-frontend`: `openapi-typescript` codegen consumes `contracts/openapi.yaml` to produce TypeScript types and TanStack Query API hooks.
- **Tooling & validation**: Contract validity is enforced via Redocly OpenAPI 3.1 linting (`@redocly/cli lint`) and `openspec validate api-contract --strict`.
