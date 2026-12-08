# frontend-contract-and-shell Specification

## Purpose

Defines contract-first TypeScript type generation from `contracts/openapi.yaml`, the typed API/SSE client, collection switching and creation, live system health diagnostics, and SSE-safe Nginx reverse-proxy packaging for `docketeer-frontend`.

## Requirements

### Requirement: Contract-generated TypeScript API types
The frontend SHALL generate TypeScript request, response, error, and SSE schema types directly from `contracts/openapi.yaml` and compile with strict TypeScript checking enabled so any contract drift fails the build.

#### Scenario: Generating and type-checking contract types
- **WHEN** the type-generation script runs against `contracts/openapi.yaml` followed by `tsc --noEmit`
- **THEN** all API payloads, `SourceCitation`, `DocumentStatus`, and `HealthResponse` types MUST match the OpenAPI contract with zero TypeScript errors

### Requirement: Collection switcher and inline collection creation
The application shell SHALL load all collections from `GET /api/v1/collections`, default to `"default"`, allow switching the active collection across both the document library and chat workspace, and provide a form to create new collections via `POST /api/v1/collections`.

#### Scenario: Creating and switching to a new collection
- **WHEN** a user submits a valid collection name and optional slug in the create-collection dialog
- **THEN** the UI MUST call `POST /api/v1/collections`, refresh the collection list, and switch the active workspace context to the newly created collection

#### Scenario: Surfacing duplicate collection conflict
- **WHEN** `POST /api/v1/collections` returns `409 Conflict` (`COLLECTION_ALREADY_EXISTS`)
- **THEN** the dialog MUST display the server error message inline without losing user input

### Requirement: Live system health indicator with dependency details
The shell header SHALL poll `GET /api/v1/health` and render an overall status badge (`ok`, `degraded`, or `unhealthy`) that expands to show per-dependency status and latency for `postgres`, `redis`, `s3`, `qdrant`, `llm`, `embeddings`, and `reranker`.

#### Scenario: Displaying degraded or unhealthy backend state
- **WHEN** `GET /api/v1/health` reports `degraded` or returns `503 unhealthy`
- **THEN** the health indicator MUST remain interactive, reflect the overall severity color/label, and list each dependency's reported status and message

### Requirement: SSE-safe reverse proxy packaging
The production container image SHALL serve the static frontend bundle via Nginx and reverse-proxy `/api/` to the backend API with proxy buffering disabled (`proxy_buffering off`), chunked transfer enabled, and extended read timeouts so SSE streams deliver events immediately.

#### Scenario: Proxying SSE streams without buffering
- **WHEN** a browser connects to `/api/v1/events` or streams `POST /api/v1/query` through the frontend Nginx container
- **THEN** Nginx MUST forward SSE frames immediately without buffering or prematurely closing long-running streams
