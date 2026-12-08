# api-conventions Specification

## Purpose

Defines the cross-cutting OpenAPI 3.1 contract structure, versioning prefix, error envelope, operational limit annotations, and component reuse conventions for the Docketeer HTTP API.

## Requirements

### Requirement: OpenAPI 3.1 contract location and versioning prefix
The contract SHALL be defined as a valid OpenAPI 3.1.0 YAML document at `contracts/openapi.yaml` and every exposed HTTP endpoint path SHALL use the `/api/v1` base path prefix.

#### Scenario: Contract version and path prefix validation
- **WHEN** `contracts/openapi.yaml` is inspected or parsed by an OpenAPI 3.1 validator
- **THEN** the root `openapi` field MUST be `3.1.0` and every declared endpoint MUST resolve under `/api/v1`

### Requirement: Operation identifiers, tags, and realistic examples
Every operation in `contracts/openapi.yaml` MUST define a unique `operationId`, at least one top-level declared `tag`, and realistic request and response examples for its payloads.

#### Scenario: Client codegen and documentation completeness
- **WHEN** `contracts/openapi.yaml` is linted with Redocly or consumed by `openapi-typescript`
- **THEN** every operation MUST have a unique camelCase `operationId`, a tag matching the top-level `tags` array, and example payloads reflecting realistic RAG documents, citations, and events

### Requirement: Unified error response envelope and ErrorCode enum
All 4xx and 5xx responses across every endpoint SHALL return a reusable `Error` schema containing `code` (bound to a documented `ErrorCode` enum), human-readable `message`, and optional structured `details`.

#### Scenario: Client handles any 4xx or 5xx API error
- **WHEN** an endpoint defines a 400, 404, 409, 413, 415, 422, 429, 500, or 503 error response
- **THEN** the response MUST reference a reusable entry in `components/responses` whose `application/json` schema references `#/components/schemas/Error` with a value from `ErrorCode`

### Requirement: Reusable components for schemas and responses
Shared data models, query parameters, headers, and error responses SHALL be defined once under `components/schemas`, `components/parameters`, `components/headers`, and `components/responses` and referenced via `$ref`.

#### Scenario: Schema deduplication across operations
- **WHEN** multiple operations share models such as `Error`, `DocumentStatus`, `SourceCitation`, or error responses
- **THEN** those operations MUST reference the shared definitions in `components/` rather than duplicating inline schemas

### Requirement: Operational limits documented via x- extensions
The contract SHALL document operational limits—including maximum upload file size, maximum files per upload batch, maximum query length, maximum conversation history turns, and pagination bounds—using structured OpenAPI `x-` vendor extensions.

#### Scenario: Inspecting platform limits in the contract
- **WHEN** a backend implementer or frontend developer reads `contracts/openapi.yaml`
- **THEN** top-level and operation-level `x-` extensions (such as `x-limits`) MUST declare machine-readable limit values alongside human-readable descriptions

### Requirement: Redocly OpenAPI 3.1 lint compliance
The contract at `contracts/openapi.yaml` SHALL pass Redocly CLI OpenAPI 3.1 validation with zero errors.

#### Scenario: Running Redocly lint against the contract
- **WHEN** Redocly lint is executed on `contracts/openapi.yaml`
- **THEN** validation MUST exit with status code 0 and report zero schema or specification errors
