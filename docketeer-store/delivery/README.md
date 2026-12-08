# Docketeer Kubernetes & KEDA Delivery Runbook

This directory (`docketeer-store/delivery/`) holds the declarative Kubernetes Helm v3 chart and environment profiles for deploying **Docketeer** across Amazon EKS and on-premises NVIDIA GPU clusters.

## Chart Layout

```text
delivery/
├── README.md
└── helm/docketeer/
    ├── Chart.yaml
    ├── values.yaml                  # Base hardened defaults
    ├── values-aws-eks.yaml          # AWS EKS + Bedrock + IRSA S3 + ElastiCache TLS + Qdrant Cloud
    ├── values-onprem-gpu.yaml       # On-Prem K8s + vLLM + Infinity + NVIDIA GPU worker-parse
    └── templates/
        ├── _helpers.tpl
        ├── serviceaccount.yaml      # IRSA / EKS Pod Identity annotations
        ├── configmap.yaml           # Non-sensitive runtime config
        ├── secret.yaml              # Optional inline secret (prefer secrets.existingSecret)
        ├── job-migrations.yaml      # Helm pre-install,pre-upgrade hook: alembic upgrade head
        ├── deployment-api.yaml      # FastAPI / uvicorn (non-root UID 1000, /healthz, /api/v1/health)
        ├── service-api.yaml
        ├── deployment-frontend.yaml # Unprivileged Nginx (UID 101, /healthz, SSE-safe /api/ proxy)
        ├── service-frontend.yaml
        ├── deployment-worker-parse.yaml  # Pool 1: Docling + selective OCR (heartbeat liveness)
        ├── deployment-worker-embed.yaml  # Pool 2: Dense + BM25 + Qdrant (heartbeat liveness)
        ├── hpa.yaml                 # autoscaling/v2 HPA for api & frontend
        ├── keda-scaledobjects.yaml  # KEDA redis-streams ScaledObjects + TriggerAuthentication
        ├── pdb.yaml                 # PodDisruptionBudgets for api & frontend
        ├── networkpolicy.yaml       # Default-deny ingress + explicit allow-list egress
        ├── ingress.yaml             # SSE-safe Ingress (proxy-buffering off, 600s timeouts, 512m uploads)
        └── servicemonitor.yaml      # Optional Prometheus Operator ServiceMonitor (/metrics)
```

## Prerequisites

- Kubernetes `>= 1.29` and Helm `>= 3.14`
- **KEDA** (`>= 2.14`) installed in the cluster when `keda.enabled=true`
- **Ingress controller** (e.g., `ingress-nginx`) when `ingress.enabled=true`
- **Prometheus Operator** (`kube-prometheus-stack`) when `monitoring.serviceMonitor.enabled=true`
- External backing services: PostgreSQL 16 (RDS or self-hosted), Valkey/Redis 7 (ElastiCache or self-hosted), S3 / SeaweedFS, and Qdrant.

## Production Secret Contract (`secrets.existingSecret`)

Create a Kubernetes Secret (recommended via External Secrets Operator / AWS Secrets Manager) before installing:

```bash
kubectl create namespace docketeer

kubectl -n docketeer create secret generic docketeer-prod-secrets \
  --from-literal=DATABASE_URL='postgresql+asyncpg://docketeer:STRONG_PASSWORD@rds-host:5432/docketeer' \
  --from-literal=REDIS_URL='rediss://:VALKEY_TOKEN@valkey-host:6379/0' \
  --from-literal=KEDA_REDIS_ADDRESS='valkey-host:6379' \
  --from-literal=KEDA_REDIS_PASSWORD='VALKEY_TOKEN' \
  --from-literal=QDRANT_API_KEY='QDRANT_KEY'
```

> On AWS EKS with IRSA or Pod Identity, **do not** store static `S3_ACCESS_KEY` / `S3_SECRET_KEY` or Bedrock keys. Attach an IAM role via `serviceAccount.annotations."eks.amazonaws.com/role-arn"` granting least-privilege `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucket`, `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream`, and `bedrock:Rerank`.

## Deploy & Upgrade

### AWS EKS Profile (Bedrock + IRSA + KEDA)

```bash
helm upgrade --install docketeer delivery/helm/docketeer \
  --namespace docketeer --create-namespace \
  -f delivery/helm/docketeer/values-aws-eks.yaml \
  --set serviceAccount.annotations."eks\.amazonaws\.com/role-arn"="arn:aws:iam::YOUR_ACCOUNT:role/docketeer-eks-role"
```

### On-Premises GPU Profile (vLLM + Infinity + NVIDIA GPU)

```bash
helm upgrade --install docketeer delivery/helm/docketeer \
  --namespace docketeer --create-namespace \
  -f delivery/helm/docketeer/values-onprem-gpu.yaml \
  --set secrets.existingSecret="docketeer-onprem-secrets"
```

### Rollback

```bash
helm -n docketeer history docketeer
helm -n docketeer rollback docketeer <REVISION>
```

## Operational Notes

- **Safe Migrations**: `job-migrations.yaml` runs `alembic upgrade head` once per release as a Helm `pre-install,pre-upgrade` hook before pods roll out. `api` replicas start `uvicorn` directly without concurrent migration races.
- **KEDA Two-Pool Autoscaling**:
  - `worker-parse` scales independently on `stream:parse` (`workers:parse`, default `pendingEntriesCount: 2`, `terminationGracePeriodSeconds: 60` > `45s` worker drain grace).
  - `worker-embed` scales independently on `stream:embed` (`workers:embed`, default `pendingEntriesCount: 5`, `terminationGracePeriodSeconds: 60`).
- **Probes & Observability**:
  - `api` liveness: `GET /healthz` (process-only, never fails on downstream outages); readiness: `GET /api/v1/health`; Prometheus scrape: `GET /metrics`.
  - `frontend` liveness & readiness: `GET /healthz` served directly by Nginx.
  - `worker-parse` & `worker-embed` liveness: `exec` check confirming the worker heartbeat file was updated within the last 2 minutes.

## Local Validation

```bash
helm lint delivery/helm/docketeer
helm template docketeer delivery/helm/docketeer
helm template docketeer delivery/helm/docketeer -f delivery/helm/docketeer/values-aws-eks.yaml
helm template docketeer delivery/helm/docketeer -f delivery/helm/docketeer/values-onprem-gpu.yaml
```
