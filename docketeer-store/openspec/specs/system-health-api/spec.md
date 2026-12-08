# system-health-api Specification

## Purpose

Defines the HTTP API contract for system liveness and per-dependency readiness diagnostics across data stores, message broker, vector database, and model inference providers.

## Requirements

### Requirement: System health and dependency diagnostics endpoint
The API SHALL expose `GET /api/v1/health` returning overall service health (`ok`, `degraded`, or `unhealthy`), service version, timestamp, and per-dependency status entries for `postgres`, `redis`, `s3`, `qdrant`, `llm`, `embeddings`, and `reranker`.

#### Scenario: All core and inference dependencies are healthy
- **WHEN** a client or orchestrator probe sends `GET /api/v1/health` and all dependencies respond normally
- **THEN** the contract MUST define a `200 OK` JSON response referencing `#/components/schemas/HealthResponse` with overall `status: "ok"` and every dependency entry (`postgres`, `redis`, `s3`, `qdrant`, `llm`, `embeddings`, `reranker`) reporting `status`, optional `latency_ms`, and optional `message`

#### Scenario: Optional or non-blocking dependency is degraded or disabled
- **WHEN** a non-critical dependency (such as an optional `reranker` disabled in CPU dev mode) is disabled or degraded while core stores remain operational
- **THEN** the contract MUST allow `200 OK` with overall `status: "degraded"` and the corresponding dependency reporting `status: "disabled"` or `"degraded"`

#### Scenario: Critical dependency is unreachable
- **WHEN** one or more core dependencies (`postgres`, `redis`, `s3`, `qdrant`, `llm`, or `embeddings`) are unreachable
- **THEN** the contract MUST define a `503 Service Unavailable` JSON response returning the `HealthResponse` structure with overall `status: "unhealthy"` and failing dependencies marked `"unavailable"`

### Requirement: Reusable dependency health status schema
The contract SHALL define reusable `DependencyStatus` and `HealthResponse` schemas under `components/schemas` so container healthchecks, Kubernetes probes, and frontend status indicators share one strongly typed contract.

#### Scenario: Generating typed health client models
- **WHEN** `openapi-typescript` generates types from `contracts/openapi.yaml`
- **THEN** `HealthResponse`, `OverallHealthStatus`, `DependencyHealth`, and `DependencyHealthStatus` MUST be exported as named schemas under `components/schemas`
