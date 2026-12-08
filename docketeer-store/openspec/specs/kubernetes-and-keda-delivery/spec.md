# kubernetes-and-keda-delivery Specification

## Purpose

Defines the production Kubernetes Helm v3 delivery chart and tier profiles under `docketeer-store/delivery/` for deploying hardened, horizontally autoscalable Docketeer API, frontend, and KEDA-driven ingestion worker pools across Amazon EKS and on-premises GPU clusters.

## Requirements

### Requirement: Production Helm v3 chart for multirepo platform workloads
The `docketeer-store` repository SHALL provide a valid Helm v3 chart at `delivery/helm/docketeer/` deploying `api`, `frontend`, `worker-parse`, and `worker-embed` as independent Deployments with explicit resource requests/limits, non-root Pod and Container security contexts (`runAsNonRoot: true`, `allowPrivilegeEscalation: false`, dropped `ALL` capabilities, `RuntimeDefault` seccomp), liveness/readiness probes, and graceful termination periods.

#### Scenario: Linting and rendering default Helm manifests
- **WHEN** an operator runs `helm lint` and `helm template` against `delivery/helm/docketeer/`
- **THEN** Helm MUST exit with status 0 and render hardened Deployments and Services for `api`, `frontend`, `worker-parse`, and `worker-embed`, with `api` probed via `/healthz` and `/api/v1/health` and workers probed via heartbeat file freshness

### Requirement: Safe database migration Helm hook separating migrations from API replicas
The Helm chart SHALL run Alembic migrations (`alembic upgrade head`) via a dedicated Kubernetes `Job` annotated with Helm `pre-install,pre-upgrade` hooks while starting `api` pods directly with `uvicorn`, preventing concurrent schema migration races across scaled API replicas.

#### Scenario: Rendering pre-upgrade migration Job and API container command
- **WHEN** `helm template` renders the chart with migrations enabled
- **THEN** a `Job` with `"helm.sh/hook": pre-install,pre-upgrade` MUST execute `alembic upgrade head` using the `api` image and secrets, and the `api` Deployment container MUST run `uvicorn` without inline migrations

### Requirement: KEDA Redis Streams autoscaling for two-pool workers and HPA for stateless tiers
The Helm chart SHALL render KEDA `ScaledObject` (`keda.sh/v1alpha1`) and `TriggerAuthentication` resources scaling `worker-parse` on `stream:parse` (`workers:parse`) and `worker-embed` on `stream:embed` (`workers:embed`), alongside `HorizontalPodAutoscaler` (`autoscaling/v2`) resources for `api` and `frontend`.

#### Scenario: Rendering KEDA ScaledObjects for Pool 1 and Pool 2 workers
- **WHEN** `helm template` renders the chart with `keda.enabled=true`
- **THEN** two `ScaledObject` manifests MUST target the `worker-parse` and `worker-embed` Deployments using the `redis-streams` trigger bound to `stream:parse`/`workers:parse` and `stream:embed`/`workers:embed` with configurable lag thresholds and min/max replica bounds

### Requirement: Network isolation, availability budgets, SSE-safe Ingress, and metrics discovery
The Helm chart SHALL support `PodDisruptionBudget` (`policy/v1`), default-deny plus explicit-allow `NetworkPolicy` (`networking.k8s.io/v1`), an SSE-safe `Ingress` (disabling proxy buffering and configuring extended read timeouts for `/api/v1/events` and `/api/v1/query`), and an optional Prometheus `ServiceMonitor` (`monitoring.coreos.com/v1`) scraping `api` `/metrics`.

#### Scenario: Rendering high-availability, network policy, Ingress, and ServiceMonitor manifests
- **WHEN** `helm template` renders the chart with `ingress.enabled=true`, `networkPolicy.enabled=true`, `pdb.enabled=true`, and `monitoring.serviceMonitor.enabled=true`
- **THEN** valid `PodDisruptionBudget`, `NetworkPolicy`, SSE-annotated `Ingress`, and `ServiceMonitor` resources MUST be produced without template errors

### Requirement: AWS EKS and On-Prem GPU deployment overlays with operator runbook
The Helm chart SHALL include environment overlay files `values-aws-eks.yaml` (configuring AWS Bedrock providers, Amazon S3 without static keys via IRSA/Pod Identity `ServiceAccount` annotations, external RDS/ElastiCache/Qdrant Cloud endpoints) and `values-onprem-gpu.yaml` (configuring vLLM/Infinity endpoints and NVIDIA GPU scheduling for `worker-parse`), accompanied by `delivery/README.md`.

#### Scenario: Rendering AWS EKS and On-Prem GPU value overlays cleanly
- **WHEN** an operator runs `helm template` with `-f values-aws-eks.yaml` and separately with `-f values-onprem-gpu.yaml`
- **THEN** both overlays MUST render cleanly with zero Helm errors, setting `LLM_PROVIDER=bedrock` and `ServiceAccount` IAM annotations in the EKS profile and `LLM_PROVIDER=openai_compatible` plus `nvidia.com/gpu` resources in the On-Prem GPU profile
