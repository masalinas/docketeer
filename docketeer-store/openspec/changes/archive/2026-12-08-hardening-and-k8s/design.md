# Design

## Context

See [proposal.md](file:///home/miguel/git/docketeer/docketeer-store/openspec/changes/hardening-and-k8s/proposal.md) for motivation and capability scope.

Observed baseline constraints across the three repositories:
- **`docketeer-backend`**: FastAPI application (`create_app()` in `app/main.py`) with `structlog.contextvars.merge_contextvars` already configured in `app/core/logging.py`, Redis client held in lifespan, non-root `appuser` (UID 1000) multi-target `Dockerfile`, worker heartbeat files (`/tmp/worker_parse_heartbeat`, `/tmp/worker_embed_heartbeat`) updated every 5 seconds by `StreamWorker`, and a strict `tests/test_contract_parity.py` asserting exact path equality between `app.openapi()["paths"]` and `docketeer-store/contracts/openapi.yaml`.
- **`docketeer-frontend`**: Unprivileged Nginx (`nginxinc/nginx-unprivileged`, port 8080) proxying `/api/` with `proxy_buffering off` and `600s` read/send timeouts.
- **`docketeer-store`**: Standalone planning/contract/delivery repository (`config.yaml` explicitly designates `delivery/` for deployment artifacts; zero application code). Local environment has `helm` and `kubectl` installed for chart linting and template rendering verification.

## Goals / Non-Goals

**Goals:**
- Harden backend and frontend HTTP runtimes using pure ASGI middleware (preserving zero-buffering SSE streaming) without breaking `contracts/openapi.yaml` parity.
- Provide Prometheus observability and fast process liveness endpoints decoupled from slow external dependency probes.
- Deliver a clean, linted, multi-profile Helm v3 chart in `docketeer-store/delivery/helm/docketeer/` covering stateless autoscaling (HPA), queue-driven worker autoscaling (KEDA Redis Streams), safe schema migrations, network isolation, and AWS EKS / On-Prem GPU profiles.

**Non-Goals:**
- Modifying `contracts/openapi.yaml` or introducing new public `/api/v1/*` routes or `ErrorCode` values.
- Implementing user identity/OIDC inside FastAPI (production authentication is delegated to Kubernetes Ingress/ALB/OIDC gateway or private VPC isolation).
- Provisioning underlying cloud infrastructure (VPC, EKS cluster, RDS, ElastiCache, S3 buckets, Qdrant Cloud) via Terraform/CDK; the Helm chart consumes those endpoints via values and Kubernetes Secrets.

## Decisions

### 1. Pure ASGI Middleware instead of Starlette `BaseHTTPMiddleware`
- **Decision**: Implement `RequestObservabilityMiddleware` (request ID, security headers, structured access log, Prometheus metrics) and `RateLimitMiddleware` as pure ASGI callables wrapping `app(scope, receive, send)` directly.
- **Rationale**: Starlette's `BaseHTTPMiddleware` wraps responses in background tasks that interfere with long-lived SSE streams (`/api/v1/events`, streaming `/api/v1/query`), can delay client disconnect propagation, and adds unnecessary memory overhead on 50 MiB multipart uploads. Pure ASGI hooks `http.response.start` cleanly without buffering response bodies.
- **Alternatives considered**: `BaseHTTPMiddleware` (rejected due to SSE disconnect/streaming issues); FastAPI route dependencies only (rejected because correlation IDs, security headers, and metrics must cover 404/422/500 responses too).

### 2. Infrastructure Endpoints Excluded from OpenAPI Schema (`include_in_schema=False`)
- **Decision**: Register `GET /healthz` and `GET /metrics` on a dedicated `ops_router` mounted at root with `include_in_schema=False`.
- **Rationale**: `tests/test_contract_parity.py` enforces exact path parity against `contracts/openapi.yaml` (where all public endpoints live under `/api/v1`). Excluding infrastructure probes and scrape endpoints preserves contract parity while aligning with Kubernetes and Prometheus defaults. `GET /healthz` never queries external stores so a transient Qdrant/Bedrock outage cannot trigger Kubernetes `CrashLoopBackOff` restarts (whereas `GET /api/v1/health` serves as the `readinessProbe`).
- **Alternatives considered**: Adding `/api/v1/metrics` to `contracts/openapi.yaml` (rejected—leaks internal monitoring into public API contract and forces frontend schema regeneration).

### 3. Singleton Prometheus Metrics Registry & Route-Template Label Normalization
- **Decision**: Define Prometheus metrics once at module import in `app/core/metrics.py` (`prometheus-client`) and label HTTP metrics by resolved Starlette route template (`scope["route"].path`, fallback `"unmatched"`) rather than raw URL path.
- **Rationale**: `create_app()` is instantiated many times during tests; defining metrics as module-level singletons prevents `ValueError: Duplicated timeseries in CollectorRegistry`. Normalizing path labels prevents unbounded metric cardinality from UUID document IDs (`/api/v1/documents/{document_id}`).
- **Alternatives considered**: Hand-rolled text exposition (rejected—`prometheus-client` handles histogram buckets, escaping, and OpenMetrics compliance reliably with minimal footprint).

### 4. Redis Fixed-Window Rate Limiting with Fail-Open Resilience
- **Decision**: Enforce fixed-window per-client counters in Valkey/Redis using an atomic pipeline (`INCR` + conditional `EXPIRE`) keyed by `ratelimit:{bucket}:{client_key}:{window_id}` for `POST /api/v1/documents` (`rate_limit_upload_per_minute`, default 30) and `POST /api/v1/query` (`rate_limit_query_per_minute`, default 60). Extract client identity from `X-Forwarded-For` (only when `TRUST_PROXY_HEADERS=true`) or `scope["client"]`. Default `RATE_LIMIT_ENABLED=false` in base `Settings` (enabled in K8s Helm `values.yaml` and `.env.aws.example`/`.env.gpu.example`) so local tests and dev workflows remain frictionless while production is protected by default.
- **Rationale**: Single round-trip Redis counter works consistently across horizontally scaled `api` replicas without sticky sessions, returns contract-exact `429` `Error(code="RATE_LIMITED")` + `Retry-After`, and fail-open behavior (`rate_limit_fail_open=true`) prevents Redis blips from cascading into total API outages.
- **Alternatives considered**: In-memory token bucket (rejected—inaccurate across multiple K8s replicas); slowapi/limits external dependency (rejected—unnecessary abstraction over a 40-line atomic Redis pipeline).

### 5. Frontend Nginx Header Inheritance & `/healthz`
- **Decision**: Add `location = /healthz` returning `200 '{"status":"ok"}'` directly from Nginx and set security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) at server level AND inside `location /assets/` (because Nginx's `add_header` directive in a child `location` block drops parent-level `add_header` directives).
- **Rationale**: Prevents subtle missing-header regressions on static asset responses while keeping `/api/` SSE proxy behavior (`proxy_buffering off`, `proxy_read_timeout 600s`) untouched.

### 6. Single Platform Helm v3 Chart in `docketeer-store/delivery/helm/docketeer/`
- **Decision**: Author a single self-contained Helm v3 chart (`delivery/helm/docketeer/`) managing `api`, `frontend`, `worker-parse`, `worker-embed`, Alembic pre-upgrade hook `Job`, HPA, KEDA `ScaledObject`/`TriggerAuthentication`, PDB, `NetworkPolicy`, SSE-annotated `Ingress`, and optional `ServiceMonitor`, plus two concrete overlays (`values-aws-eks.yaml`, `values-onprem-gpu.yaml`).
- **Rationale**: Keeps all four tightly coupled Docketeer workloads versioned and released atomically in one `helm upgrade --install` release, enforces consistent `ConfigMap`/`Secret` wiring and labels, and honors `config.yaml`'s multirepo rule (`docketeer-store/delivery/`).
- **Key K8s Operational Details**:
  - **Migrations**: Helm `pre-install,pre-upgrade` hook `Job` (`hook-delete-policy: before-hook-creation,hook-succeeded`) runs `alembic upgrade head`; `api` Deployment runs `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers` directly.
  - **KEDA Triggers**: `redis-streams` trigger targeting `stream:parse` / `workers:parse` (Pool 1) and `stream:embed` / `workers:embed` (Pool 2) with `pendingEntriesCount` threshold, `cooldownPeriod`, and `TriggerAuthentication` referencing the Valkey/Redis secret (`address` / `password`).
  - **Worker Probes & Graceful Drain**: Workers use `exec` liveness probes checking heartbeat file age (`< 120s`) and `terminationGracePeriodSeconds: 60` (> `shutdown_grace_seconds: 45s`) so KEDA scale-down never kills mid-flight document parsing or Qdrant upserts.
  - **Security Context**: Pod `runAsNonRoot: true`, `runAsUser: 1000`, `runAsGroup: 1000`, `fsGroup: 1000`, `seccompProfile.type: RuntimeDefault`; Container `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`; frontend uses UID `101` (`nginxinc/nginx-unprivileged` default).

## Risks / Trade-offs

- **[Risk] Fixed-window rate limiter allows up to 2x burst across a minute boundary** → Acceptable trade-off vs. Lua sliding-window complexity for upload/query protection; window size and limits remain env-configurable.
- **[Risk] Helm KEDA `ScaledObject` and Prometheus `ServiceMonitor` CRDs may not be installed in every target cluster** → Both are gated by explicit boolean flags (`keda.enabled`, `monitoring.serviceMonitor.enabled`), allowing deployment on minimal clusters while remaining enabled or opt-in per overlay.
- **[Risk] `helm template` validates Go template syntax and YAML structure, not live EKS API server admission** → Mitigate by validating rendered manifests with `helm lint`, `helm template` across all three profiles (default, AWS EKS, On-Prem GPU), and a Python YAML parser check verifying every rendered Kubernetes document parses cleanly with expected `apiVersion`, `kind`, and security contexts.
- **[Risk] `NetworkPolicy` default-deny egress can inadvertently block CoreDNS or AWS metadata/Bedrock/S3 HTTPS endpoints** → Explicitly allow UDP/TCP port 53 (DNS) and HTTPS egress (443) + configured internal service ports (Postgres 5432, Valkey 6379, Qdrant 6333/6334, SeaweedFS 8333, vLLM/Infinity 8000/7997) in egress rules, and make `networkPolicy.enabled` configurable.

## Migration Plan

1. Deploy updated `docketeer-backend` and `docketeer-frontend` container images (backward-compatible with existing Docker Compose dev and GPU stacks; rate limiting defaults off in Compose unless opted in).
2. In Kubernetes, create namespace and external credentials Secret (Postgres URL, Valkey/Redis URL, S3/Qdrant/API keys as needed), or bind IAM Role via IRSA/Pod Identity on `ServiceAccount`.
3. Run `helm upgrade --install docketeer delivery/helm/docketeer -f delivery/helm/docketeer/values-aws-eks.yaml --namespace docketeer --create-namespace`.
4. Pre-upgrade hook `Job` executes `alembic upgrade head` before rolling out `api`, `frontend`, `worker-parse`, and `worker-embed`.
5. **Rollback**: `helm rollback docketeer <revision>` restores prior Deployment images/config cleanly; database migrations remain backward-compatible.
