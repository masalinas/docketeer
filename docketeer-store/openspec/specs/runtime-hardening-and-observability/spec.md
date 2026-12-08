# runtime-hardening-and-observability Specification

## Purpose

Defines production runtime hardening and observability behaviors for the Docketeer API and frontend proxy, including request correlation, CORS, HTTP security headers, distributed rate limiting, fast process liveness probes, and Prometheus metrics while keeping the OpenAPI 3.1 contract unchanged.

## Requirements

### Requirement: Request correlation ID propagation and structured request logging
Every HTTP response from the API SHALL include an `X-Request-ID` header echoing a valid caller-supplied `X-Request-ID` (sanitized to safe characters and bounded length) or generating a new identifier when omitted, and the request lifecycle SHALL bind `request_id` into structured log context.

#### Scenario: Propagating a caller-supplied request identifier
- **WHEN** a client sends an API request with header `X-Request-ID: req-abc-123`
- **THEN** the response MUST include `X-Request-ID: req-abc-123` and request-scoped structured logs MUST carry `request_id="req-abc-123"`

#### Scenario: Generating a request identifier when missing or unsafe
- **WHEN** a client sends an API request without `X-Request-ID` or with control characters
- **THEN** the API MUST generate a valid non-empty request ID and return it in the response `X-Request-ID` header

### Requirement: Configurable CORS and defensive HTTP security headers
The API SHALL apply configurable CORS rules via `CORS_ALLOWED_ORIGINS` and attach defensive security response headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`) to responses; the frontend Nginx reverse proxy SHALL attach equivalent security headers and expose a lightweight `GET /healthz` probe without buffering `/api/` SSE traffic.

#### Scenario: API response carries defensive security headers and configured CORS
- **WHEN** a browser sends a request from an origin listed in `CORS_ALLOWED_ORIGINS`
- **THEN** the API response MUST include `Access-Control-Allow-Origin` matching that origin alongside `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: strict-origin-when-cross-origin`

#### Scenario: Frontend proxy serves security headers and liveness probe
- **WHEN** the frontend Nginx configuration is rendered and queried at `/healthz` or `/`
- **THEN** `/healthz` MUST return HTTP `200` without proxying to the backend, security headers MUST be present, and `/api/` MUST keep `proxy_buffering off`

### Requirement: Distributed Redis-backed rate limiting on ingestion and query endpoints
When rate limiting is enabled, the API SHALL enforce configurable per-client fixed-window limits via Valkey/Redis on `POST /api/v1/documents` and `POST /api/v1/query`, emitting `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` headers and returning HTTP `429` with the contract `Error(code="RATE_LIMITED")` envelope and `Retry-After` header once exceeded.

#### Scenario: Rejecting requests above the configured rate limit
- **WHEN** a client exceeds the configured window limit on `POST /api/v1/query` or `POST /api/v1/documents`
- **THEN** the API MUST respond with HTTP `429`, JSON body matching `Error(code="RATE_LIMITED")`, and a positive integer `Retry-After` header

#### Scenario: Fail-open resilience when Redis is temporarily unavailable
- **WHEN** rate limiting is enabled with fail-open mode and the Redis rate-limit check raises a connection error
- **THEN** the API MUST log a warning and allow the request through instead of returning HTTP `500`

### Requirement: Infrastructure liveness probe and Prometheus metrics endpoint without breaking OpenAPI parity
The API SHALL expose `GET /healthz` (returning HTTP `200` with `{"status": "ok"}` without querying external stores) and `GET /metrics` (returning Prometheus text exposition metrics for HTTP requests, latency histograms, active SSE streams, and RAG queries), both excluded from the OpenAPI schema so `contracts/openapi.yaml` parity remains exact.

#### Scenario: Fast process liveness probe independent of downstream stores
- **WHEN** an orchestrator sends `GET /healthz` while Postgres, Redis, or Qdrant is unreachable
- **THEN** the API MUST still return HTTP `200` with `{"status": "ok"}`

#### Scenario: Scraping Prometheus metrics and verifying OpenAPI contract parity
- **WHEN** Prometheus scrapes `GET /metrics` after API traffic and the OpenAPI contract parity test runs
- **THEN** `/metrics` MUST return `200` with Prometheus text payload including HTTP request counters and latency histograms, and the generated OpenAPI paths MUST still exactly match `contracts/openapi.yaml`
