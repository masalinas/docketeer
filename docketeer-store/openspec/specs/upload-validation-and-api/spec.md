# upload-validation-and-api Specification

## Purpose

Defines HTTP upload validation rules, unified error mapping, live dependency health reporting, contract-preserving query stubbing, and automated OpenAPI 3.1 parity verification for the FastAPI gateway.

## Requirements

### Requirement: Streamed multipart upload validation and format enforcement
The API SHALL validate every uploaded file in `POST /api/v1/documents` against batch count (max 10 files), streamed byte size (max 50 MiB), non-empty content, extension and magic-byte/MIME match for `pdf`, `docx`, `pptx`, `txt`, `md`, `png`, and `jpg`, and pre-flight PDF encryption detection before storing or enqueueing.

#### Scenario: Rejecting oversized batches or files
- **WHEN** a client uploads more than 10 files in one request or any file exceeding 50 MiB
- **THEN** the API MUST return `413 Payload Too Large` with `ErrorCode.TOO_MANY_FILES` or `ErrorCode.FILE_TOO_LARGE`

#### Scenario: Rejecting spoofed or unsupported file types
- **WHEN** a client uploads a non-PDF payload renamed to `.pdf` or an unsupported file type such as `.zip`
- **THEN** the API MUST return `415 Unsupported Media Type` with `ErrorCode.INVALID_FILE_TYPE`

#### Scenario: Rejecting empty files and password-protected PDFs
- **WHEN** a client uploads a 0-byte file or an encrypted PDF requiring a password
- **THEN** the API MUST return `400 Bad Request` with `ErrorCode.EMPTY_FILE` or `ErrorCode.ENCRYPTED_DOCUMENT` respectively

#### Scenario: Rejecting uploads to an unknown collection
- **WHEN** a client submits `POST /api/v1/documents` with a `collection_id` that does not exist
- **THEN** the API MUST return `404 Not Found` with `ErrorCode.COLLECTION_NOT_FOUND`

### Requirement: Lightweight document status polling response
`GET /api/v1/documents/{document_id}/status` SHALL return the document's current status payload and include the `Retry-After` response header whenever the document is in a non-terminal state (`queued`, `parsing`, `chunking`, `embedding`, or `indexing`).

#### Scenario: Polling a non-terminal document
- **WHEN** a client requests `GET /api/v1/documents/{document_id}/status` for a `queued` document
- **THEN** the API MUST return `200 OK` with `status: "queued"` and a `Retry-After` integer header matching the configured poll interval

#### Scenario: Polling a terminal document
- **WHEN** a client requests `GET /api/v1/documents/{document_id}/status` for a `ready` or `failed` document
- **THEN** the API MUST return `200 OK` with the terminal status (and `error` if `failed`) without a `Retry-After` header

### Requirement: Unified error envelope for all HTTP and validation exceptions
Every 4xx and 5xx response emitted by the API—including framework validation errors and unhandled internal exceptions—SHALL be serialized using the contract `Error` schema (`code`, `message`, optional `details`) with a valid `ErrorCode`.

#### Scenario: Framework request validation failure
- **WHEN** a client submits malformed query parameters or an invalid JSON body
- **THEN** the API MUST return `422 Unprocessable Entity` serialized as `{code: "VALIDATION_ERROR", message, details}` rather than a framework-default error body

### Requirement: Live dependency health diagnostics
`GET /api/v1/health` SHALL probe configured storage and broker dependencies (`postgres`, `redis`, `s3`, and optional `qdrant`), report unconfigured inference providers (`llm`, `embeddings`, `reranker`) as `disabled`, return `200 OK` (`ok` or `degraded`) when core dependencies are reachable, and return `503 Service Unavailable` (`unhealthy`) when any critical dependency fails.

#### Scenario: Core dependencies reachable while inference providers are disabled
- **WHEN** `postgres`, `redis`, and `s3` respond within timeout while inference providers are not yet enabled in this change
- **THEN** `GET /api/v1/health` MUST return `200 OK` with overall `status: "degraded"` and per-dependency status entries for all 7 dependencies

#### Scenario: Core dependency unreachable
- **WHEN** `postgres`, `redis`, or `s3` fails its health probe
- **THEN** `GET /api/v1/health` MUST return `503 Service Unavailable` with overall `status: "unhealthy"` and the failing dependency marked `"unavailable"`

### Requirement: Contract-preserving RAG query stub
Until the retrieval pipeline is implemented in a subsequent change, `POST /api/v1/query` SHALL validate incoming requests against the contract schema and return `503 Service Unavailable` with `ErrorCode.MODEL_UNAVAILABLE`.

#### Scenario: Calling query endpoint before retrieval is enabled
- **WHEN** a client sends a valid `POST /api/v1/query` request
- **THEN** the API MUST respond with `503 Service Unavailable` and `ErrorCode.MODEL_UNAVAILABLE`

### Requirement: Automated OpenAPI 3.1 contract parity verification
The backend test suite SHALL verify that the live FastAPI application's generated OpenAPI specification matches `contracts/openapi.yaml` (resolved via `CONTRACT_PATH` or sibling `../docketeer-store/contracts/openapi.yaml`) across all paths, HTTP methods, `operationId`s, status codes, and shared schema names.

#### Scenario: Running backend contract parity test
- **WHEN** the test suite executes the contract parity test against `contracts/openapi.yaml`
- **THEN** every path, method, `operationId`, status code, and core schema in `contracts/openapi.yaml` MUST be verified present and aligned with the FastAPI app
