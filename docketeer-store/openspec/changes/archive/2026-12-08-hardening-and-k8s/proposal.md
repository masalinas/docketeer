# Proposal

## Why

Docketeer's end-to-end ingestion, retrieval, React UI, On-Prem GPU overlay, and AWS Bedrock providers are now implemented, but the platform lacks production runtime hardening (request tracing, CORS, security headers, distributed rate limiting, Prometheus metrics, and dedicated liveness probes) as well as declarative Kubernetes and KEDA delivery manifests. Completing this final roadmap milestone makes the multirepo platform safe, observable, and horizontally autoscalable on Amazon EKS and on-premises Kubernetes clusters without altering the frozen OpenAPI 3.1 contract.

## What Changes

- **Backend runtime hardening & observability (`docketeer-backend`)**:
  - Add request correlation middleware (`X-Request-ID` propagation/generation) bound to `structlog.contextvars` with structured request completion logs.
  - Add configurable CORS middleware (`CORS_ALLOWED_ORIGINS`) and defensive HTTP security headers middleware (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control` on API responses).
  - Add Redis/Valkey-backed fixed-window rate limiting middleware for write/query endpoints (`POST /api/v1/documents`, `POST /api/v1/query`), returning contract-compliant `429` (`ErrorCode.RATE_LIMITED`) with `Retry-After` and `X-RateLimit-*` headers, configurable fail-open behavior, and opt-out for tests/dev.
  - Expose infrastructure-only operational endpoints (`include_in_schema=False` to preserve 100% OpenAPI contract parity): `GET /healthz` (fast process liveness probe independent of external stores) and `GET /metrics` (Prometheus text exposition with HTTP latency/request counters, active SSE gauges, and RAG query metrics).
- **Frontend reverse proxy hardening (`docketeer-frontend`)**:
  - Add a lightweight `GET /healthz` endpoint to `nginx.conf.template` for Kubernetes liveness/readiness probes.
  - Add defensive HTTP security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) while preserving zero-buffering SSE proxying under `/api/`.
- **Production Kubernetes & KEDA Helm delivery (`docketeer-store/delivery/`)**:
  - Create a Helm v3 chart at `docketeer-store/delivery/helm/docketeer/` deploying `api`, `frontend`, `worker-parse`, and `worker-embed` as hardened non-root workloads (`runAsNonRoot`, `allowPrivilegeEscalation: false`, dropped capabilities, `RuntimeDefault` seccomp) with `ServiceAccount` IRSA/Pod Identity support.
  - Run `alembic upgrade head` in a dedicated Helm `pre-install,pre-upgrade` hook `Job` while running `api` pods directly with `uvicorn` to avoid multi-replica migration races.
  - Configure KEDA `ScaledObject` and `TriggerAuthentication` resources scaling `worker-parse` on `stream:parse` (`workers:parse`) and `worker-embed` on `stream:embed` (`workers:embed`), plus `HorizontalPodAutoscaler` for `api` and `frontend`.
  - Add `PodDisruptionBudget`, default-deny + allow-list `NetworkPolicy`, SSE-safe `Ingress` (buffering disabled, 600s timeouts), optional Prometheus `ServiceMonitor`, and deployment value profiles (`values-aws-eks.yaml`, `values-onprem-gpu.yaml`) with an operator runbook (`delivery/README.md`).

## Capabilities

### New Capabilities
- `runtime-hardening-and-observability`: Production API and frontend reverse-proxy security headers, configurable CORS, `X-Request-ID` log correlation, Redis-backed rate limiting, fast `/healthz` liveness probes, and Prometheus `/metrics` instrumentation while preserving OpenAPI 3.1 contract parity.
- `kubernetes-and-keda-delivery`: Declarative Helm v3 chart and tier overlays (`values-aws-eks.yaml`, `values-onprem-gpu.yaml`) under `docketeer-store/delivery/` providing hardened non-root Deployments, Alembic migration hook Jobs, KEDA Redis Streams worker autoscaling, HPAs, PDBs, NetworkPolicies, SSE-aware Ingress, and ServiceMonitor manifests.

### Modified Capabilities
- None (the public OpenAPI 3.1 contract at `contracts/openapi.yaml` remains unchanged; operational `/healthz` and `/metrics` routes are excluded from the OpenAPI schema).

## Impact

- **`docketeer-store`**: Adds `delivery/helm/docketeer/` Helm chart, environment value overlays, and `delivery/README.md` (strictly delivery/IaC artifacts; zero application code).
- **`docketeer-backend`**: Adds `prometheus-client` dependency in `pyproject.toml`, new middleware/observability modules under `app/core/` & `app/api/ops.py`, new settings in `app/core/config.py`, and unit/integration tests covering middleware, rate limiting, metrics, liveness, and OpenAPI parity.
- **`docketeer-frontend`**: Updates `nginx.conf.template` (and README/docker notes if needed) with `/healthz` and security headers; no React API contract changes.
- **No breaking changes** to `contracts/openapi.yaml`, existing database schema, or Docker Compose workflows.
