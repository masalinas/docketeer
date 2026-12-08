# Design

## Context

See `proposal.md` (Why) for motivation and `specs/*/spec.md` for normative endpoint requirements.

`docketeer` is a greenfield multirepo private RAG platform split across three sibling repositories (`docketeer-store`, `docketeer-backend`, `docketeer-frontend`). This first change produces only the authoritative OpenAPI 3.1.0 specification at `contracts/openapi.yaml` inside `docketeer-store`. Downstream backend implementation (FastAPI + Pydantic v2 parity tests) and frontend client generation (`openapi-typescript`) depend directly on the schemas, status codes, SSE event shapes, and error codes stabilized here.

## Goals / Non-Goals

**Goals:**
- Produce a strict, Redocly-clean OpenAPI 3.1.0 contract at `contracts/openapi.yaml` that serves as the single source of truth for both FastAPI contract parity checks and `openapi-typescript` codegen.
- Lock down stable enums, pagination envelopes, SSE payload schemas, citation provenance fields, and operational limits early so downstream changes (`backend-ingestion-api` through `hardening-and-k8s`) avoid breaking contract revisions.
- Keep all shared models, parameters, headers, and error responses DRY under `components/`.

**Non-Goals:**
- Writing backend Python code, frontend TypeScript code, Dockerfiles, or infrastructure manifests.
- Defining authentication/authorization flows or OAuth2/OIDC security schemes (deferred past v1; `collection_id` provides logical isolation in v1).
- Designing internal database schemas (PostgreSQL tables, Qdrant collection internals, Redis Stream keys) beyond what is externally observable in the HTTP contract.

## Decisions

### 1. OpenAPI 3.1.0 Idioms for FastAPI + `openapi-typescript` Parity
- **Decision:** Author `contracts/openapi.yaml` in OpenAPI `3.1.0` using JSON Schema 2020-12 conventions: nullable primitives as `type: ["string", "null"]` (or `["integer", "null"]`), nullable `$ref` objects as `anyOf: [{ $ref: "..." }, { type: "null" }]`, and camelCase `operationId`s on every operation. Avoid `nullable: true` (3.0-only) and avoid polymorphic discriminator tricks that cause divergent output between FastAPI's generated OpenAPI and `openapi-typescript`.
- **Alternatives considered:**
  - *OpenAPI 3.0.3*: FastAPI 0.115+ emits OpenAPI 3.1.0 by default (Pydantic v2 uses JSON Schema 2020-12). Using 3.0.3 would create unnecessary schema diffs during backend parity tests.

### 2. Server-Sent Events (SSE) + Polling Fallback vs. WebSockets
- **Decision:** Use `text/event-stream` (SSE) for both real-time ingestion tracking (`GET /api/v1/events`) and token streaming (`POST /api/v1/query` with `stream: true`), paired with a lightweight REST fallback (`GET /api/v1/documents/{document_id}/status` with optional `Retry-After`) and `Last-Event-ID` support on `/api/v1/events`.
- **Rationale:** Both use cases are strictly server-to-client push. SSE works natively over standard HTTP/1.1 and HTTP/2, requires no sticky-session upgrade handshake across Nginx/ALB/Kubernetes Ingress, and pairs cleanly with `Cache-Control: no-cache` and `X-Accel-Buffering: no`.
- **Alternatives considered:**
  - *WebSockets*: Adds bidirectional protocol complexity, stateful connection management, and extra proxy configuration without delivering benefits for unidirectional status/token streams.
  - *Polling only*: Sufficient for ingestion status, but unacceptable for LLM token streaming UX and noisier at scale when tracking batches of hundreds of documents.

### 3. Modeling Named SSE Events in OpenAPI 3.1
- **Decision:** Declare `text/event-stream` responses with a top-level `schema` referencing a discriminated union (`oneOf`) of strongly typed event wrapper schemas in `components/schemas` (`PipelineEvent` for `GET /api/v1/events`; `QueryStreamEvent` for `POST /api/v1/query`), plus an `x-sse-events` extension mapping wire `event:` names to schema `$ref`s and realistic SSE payload examples.
- **Rationale:** OpenAPI 3.1 does not have a native keyword for SSE `event:` framing (OpenAPI 3.2 `itemSchema` is not universally supported by linters/generators yet). Defining named schemas under `components/schemas` ensures `openapi-typescript` exports usable TypeScript types for every event payload while keeping Redocly validation at zero errors.
- **Alternatives considered:**
  - *Untyped `type: string` for `text/event-stream`*: Passes linting trivially, but leaves frontend and backend with no machine-checked types for `sources`, `token`, `done`, `document.status_changed`, or `document.progress`.

### 4. Asynchronous Upload (`202 Accepted`) and Collection-Scoped SHA-256 Deduplication
- **Decision:** `POST /api/v1/documents` accepts `multipart/form-data` (`files[]` + optional `collection_id` defaulting to `"default"`) and responds immediately with `202 Accepted` containing per-file results (`{document_id, filename, collection_id, status, deduplicated}`). Deduplication is scoped to `(collection_id, sha256)` against non-`failed` documents: matching an existing document returns its `document_id`, current `status`, and `deduplicated: true`; a previously `failed` document is NOT treated as a duplicate so re-uploading retries ingestion cleanly.
- **Rationale:** Parsing/OCR on scanned documents can take tens of seconds to minutes; blocking HTTP requests breaks at scale. Scoping deduplication per collection preserves isolation between collections while preventing redundant OCR/embedding work inside the same collection.
- **Alternatives considered:**
  - *Global SHA-256 deduplication across collections*: Leaks existence of files across logical collections and complicates deletion semantics when one collection deletes a shared document.
  - *Returning `409 Conflict` on duplicate upload*: Breaks multi-file batch ergonomics where 9 files are new and 1 already exists.

### 5. Fixed 7-Stage `DocumentStatus` Lifecycle Enum
- **Decision:** Freeze the reusable `DocumentStatus` enum to `queued | parsing | chunking | embedding | indexing | ready | failed` from v1.
- **Rationale:** Maps directly to the two-pool worker architecture (`worker-parse` owns `parsing` -> `chunking`; `worker-embed` owns `embedding` -> `indexing` -> `ready`), allowing real-time progress reporting without later enum migrations.
- **Alternatives considered:**
  - *Coarse 4-state enum (`queued | processing | ready | failed`)*: Hides where bottlenecks occur (OCR vs. embedding) when observing ingestion of large batches in the UI.

### 6. Unified `Error` Envelope and Exhaustive `ErrorCode` Enum
- **Decision:** Every 4xx/5xx response references reusable `components/responses/*` entries backed by `components/schemas/Error` (`{code, message, details?}`). Define an initial `ErrorCode` enum covering all anticipated failure modes across ingestion, collections, querying, and infrastructure:
  - Client / validation: `VALIDATION_ERROR`, `INVALID_FILE_TYPE`, `FILE_TOO_LARGE`, `TOO_MANY_FILES`, `EMPTY_FILE`, `ENCRYPTED_DOCUMENT`, `INVALID_CURSOR`
  - Resource state: `COLLECTION_NOT_FOUND`, `COLLECTION_ALREADY_EXISTS`, `DOCUMENT_NOT_FOUND`
  - Rate limits / processing / infrastructure: `RATE_LIMITED`, `PARSER_FAILED`, `EMBEDDING_FAILED`, `VECTOR_STORE_UNAVAILABLE`, `MODEL_UNAVAILABLE`, `INTERNAL_ERROR`
- **Rationale:** Prevents ad-hoc error string proliferation in backend routes and enables deterministic UI error handling from generated TypeScript union types.

### 7. Operational Limits and Defaults (`x-limits`)
- **Decision:** Document concrete baseline limits in `x-limits` extensions (both at root and operation level) while keeping them configurable via backend environment variables:
  - Upload batch: `max_files_per_request: 10`, `max_file_size_bytes: 52428800` (50 MiB), `supported_extensions: ["pdf", "docx", "pptx", "txt", "md", "png", "jpg"]`
  - Pagination: `default_limit: 20`, `max_limit: 100`
  - Polling & SSE: `recommended_poll_interval_seconds: 2`, `sse_heartbeat_interval_seconds: 15`
  - RAG query: `max_query_length_chars: 4000`, `default_top_k: 6`, `max_top_k: 20`, `max_document_ids: 100`, `max_history_turns: 20`, `max_history_message_chars: 4000`
  - Collections: `collection_id` pattern `^[a-z0-9][a-z0-9_-]{0,62}$`, max `name` length `100`, max `description` length `500`
- **Rationale:** Nginx `client_max_body_size`, frontend client-side validation, and FastAPI validation all need agreed baseline limits from day 1.

### 8. Health Endpoint Status Semantics (`GET /api/v1/health`)
- **Decision:** Return `HealthResponse` with `status: "ok" | "degraded" | "unhealthy"` and an explicit `dependencies` map containing `postgres`, `redis`, `s3`, `qdrant`, `llm`, `embeddings`, and `reranker`, each with `status: "ok" | "degraded" | "unavailable" | "disabled"`. Map `ok` and `degraded` (e.g., optional reranker disabled in CPU dev mode) to HTTP `200 OK`, and `unhealthy` (any core dependency unavailable) to HTTP `503 Service Unavailable`.
- **Rationale:** Allows container healthchecks and Kubernetes readiness probes to evaluate `/api/v1/health` directly via HTTP status code while giving operators and the UI granular visibility per dependency.

## Risks / Trade-offs

- **[SSE schema drift between OpenAPI and runtime framing]** → Mitigation: Define concrete JSON schemas for every SSE event payload under `components/schemas` and enforce backend serialization against those exact Pydantic models in `backend-ingestion-api` and `rag-retrieval-api`.
- **[Multipart `files[]` field naming differences in FastAPI vs. OpenAPI 3.1]** → Mitigation: Verify field naming (`files`) against FastAPI's `UploadFile` conventions and cover with an automated OpenAPI parity test in Change 02 (`backend-ingestion-api`).
- **[Mid-stream LLM failure after `200 OK` headers are flushed]** → Mitigation: Explicitly specify a terminal `error` SSE event carrying the `Error` schema so clients handle stream aborts gracefully instead of hanging.
- **[Limit values evolving per deployment (16GB laptop vs. RTX 5090 vs. AWS EKS)]** → Mitigation: Document contract limits as default/baseline contract bounds in `x-limits` while allowing runtime tightening/loosening via environment variables without breaking schema compatibility.

## Migration Plan

Greenfield contract (no existing API consumers to migrate).
1. Author `docketeer-store/contracts/openapi.yaml` during `/openspec-apply-change api-contract`.
2. Validate with Redocly CLI (`npx -y @redocly/cli lint contracts/openapi.yaml`) and strict OpenSpec validation (`openspec validate api-contract --strict --store docketeer-store`).
3. Downstream repos resolve the contract via `CONTRACT_PATH` (defaulting to `../docketeer-store/contracts/openapi.yaml` in dev layout) for backend parity tests and frontend `openapi-typescript` generation.
