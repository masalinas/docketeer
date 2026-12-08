# collections-api Specification

## Purpose

Defines the HTTP API contract for listing and creating document collections that provide lightweight workspace isolation without authentication in v1.

## Requirements

### Requirement: List available collections
The API SHALL expose `GET /api/v1/collections` to return all available collections, and the built-in `"default"` collection MUST always be present.

#### Scenario: Listing collections on a fresh deployment
- **WHEN** a client sends `GET /api/v1/collections`
- **THEN** the contract MUST define a `200 OK` JSON response listing collections including metadata (`collection_id`, `name`, optional `description`, `document_count`, `created_at`) with `"default"` always included

### Requirement: Create a new collection
The API SHALL expose `POST /api/v1/collections` accepting a collection definition (`name` and optional `collection_id` / `description`) and returning `201 Created` with the created collection resource.

#### Scenario: Creating a valid collection
- **WHEN** a client sends `POST /api/v1/collections` with a valid unique collection name or identifier
- **THEN** the contract MUST define a `201 Created` JSON response containing the created collection object with its `collection_id`, `name`, `document_count` initialized to `0`, and `created_at` timestamp

#### Scenario: Creating a duplicate collection
- **WHEN** a client attempts to create a collection whose identifier already exists (including `"default"`)
- **THEN** the contract MUST define a `409 Conflict` response using the unified `Error` schema with a conflict `ErrorCode`

#### Scenario: Creating a collection with invalid fields
- **WHEN** a client sends a malformed collection identifier or missing required fields
- **THEN** the contract MUST define `400 Bad Request` / `422 Unprocessable Entity` responses using the unified `Error` schema

### Requirement: No authentication required in v1
Collection operations SHALL NOT require authentication headers or security schemes in v1, relying on collection identifiers for lightweight logical isolation.

#### Scenario: Unauthenticated access to collections
- **WHEN** a client calls `GET /api/v1/collections` or `POST /api/v1/collections` without credentials
- **THEN** the OpenAPI contract MUST declare no required `security` schemes on those operations in v1
