# Tasks

## 1. Backend Observability, Security Middleware & Operational Endpoints (`docketeer-backend`)

- [x] 1.1 Add `prometheus-client` dependency to `docketeer-backend/pyproject.toml` (and update `uv.lock`), extend `app/core/config.py` with hardening settings (`cors_allowed_origins`, `security_headers_enabled`, `trust_proxy_headers`, `rate_limit_enabled`, `rate_limit_window_seconds`, `rate_limit_upload_per_minute`, `rate_limit_query_per_minute`, `rate_limit_fail_open`, `metrics_enabled`), and verify `uv sync` and `uv run mypy app` succeed.
- [x] 1.2 Implement singleton Prometheus metrics (`app/core/metrics.py`), pure ASGI `RequestObservabilityMiddleware` (`app/core/middleware.py`: `X-Request-ID` sanitization/propagation, `structlog.contextvars` binding, defensive HTTP security headers, route-normalized HTTP metrics, active SSE gauge), and `app/api/ops.py` (`GET /healthz` and `GET /metrics` with `include_in_schema=False`), wire them plus conditional `CORSMiddleware` into `app/main.py`, and verify with unit/integration tests in `tests/test_hardening.py` and `tests/test_contract_parity.py`.
- [x] 1.3 Implement pure ASGI Redis-backed fixed-window `RateLimitMiddleware` (`app/core/rate_limit.py`) targeting `POST /api/v1/documents` and `POST /api/v1/query` with `X-RateLimit-*` headers, `429` `Error(code="RATE_LIMITED")` + `Retry-After`, and fail-open resilience, wire it in `app/main.py` alongside `application.state.redis_client`, update `.env.example`/`.env.gpu.example`/`.env.aws.example` with hardening settings, and verify with `tests/test_rate_limit.py` and full `uv run pytest`, `uv run ruff check .`, `uv run mypy app`.

## 2. Frontend Nginx Hardening & Liveness Probe (`docketeer-frontend`)

- [x] 2.1 Update `docketeer-frontend/nginx.conf.template` to add `GET /healthz` returning HTTP `200` JSON without proxying to `/api/`, attach defensive security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) at server and `/assets/` scopes while preserving SSE zero-buffering on `/api/`, document the probe/headers in `docketeer-frontend/README.md`, and verify `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`, and `docker compose config -q`.

## 3. Production Helm v3 Chart & KEDA Delivery (`docketeer-store/delivery/`)

- [x] 3.1 Scaffold the Helm v3 chart at `docketeer-store/delivery/helm/docketeer/` (`Chart.yaml`, `values.yaml`, `templates/_helpers.tpl`, `serviceaccount.yaml`, `configmap.yaml`, `secret.yaml`) and hardened non-root workloads (`deployment-api.yaml`, `service-api.yaml`, `deployment-frontend.yaml`, `service-frontend.yaml`, `deployment-worker-parse.yaml`, `deployment-worker-embed.yaml`, `job-migrations.yaml` with `pre-install,pre-upgrade` hook running `alembic upgrade head`), and verify `helm lint delivery/helm/docketeer` exits 0.
- [x] 3.2 Add autoscaling, resilience, isolation, and observability templates (`hpa.yaml` for `api`/`frontend`, `keda-scaledobjects.yaml` for `worker-parse` on `stream:parse`/`workers:parse` and `worker-embed` on `stream:embed`/`workers:embed` with `TriggerAuthentication`, `pdb.yaml`, `networkpolicy.yaml`, SSE-annotated `ingress.yaml`, and optional `servicemonitor.yaml`), and verify `helm lint` and `helm template` with all optional resources enabled exit 0.
- [x] 3.3 Author deployment profiles `delivery/helm/docketeer/values-aws-eks.yaml` (Bedrock + IRSA/Pod Identity S3 + external RDS/ElastiCache/Qdrant Cloud) and `delivery/helm/docketeer/values-onprem-gpu.yaml` (vLLM + Infinity + NVIDIA GPU `worker-parse`), write the operator runbook at `delivery/README.md`, and verify `helm template` renders clean valid YAML across default, AWS EKS, and On-Prem GPU profiles.

## 4. End-to-End Verification

- [x] 4.1 Run full cross-repo verification: backend (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app`, `uv run pytest -v`), frontend (`npm run typecheck`, `npm run lint`, `npm test`, `npm run build`), and store delivery (`helm lint` + `helm template` YAML/schema verification script across default, `values-aws-eks.yaml`, and `values-onprem-gpu.yaml`) with zero errors.
