# Proposal

## Why

All eight platform milestones of Docketeer (OpenAPI 3.1 contract, FastAPI ingestion/retrieval gateway, two-pool Docling & Qdrant workers, React 19 UI, On-Prem RTX 5090 GPU & AWS Bedrock adapters, runtime hardening, and Kubernetes/KEDA Helm delivery) are complete across three sibling repositories, but there is no unified, publication-grade technical architecture PDF onboarding engineers and architects across the entire system. Producing a reproducible Spanish technical document modeled on the visual style of `k8s-cluster-kubeadm.pdf` fills that gap with navigable architecture explanations, diagrams, folder trees, and stack inventories.

## What Changes

- Create a reproducible technical documentation generator (`docketeer-store/docs/generate_technical_pdf.py`) and rendered HTML source (`docketeer-store/docs/doc-technical.html`) that compiles the final A4 technical manual at `docketeer-store/docs/doc-technical.pdf` via headless Google Chrome and `pypdf`.
- Match the visual design language of `/home/miguel/git/poc-training-k8s-cluster-kubeadm/k8s-cluster-kubeadm.pdf`: A4 portrait cover page (badge, two-tone title, project executive summary, 2-column metadata grid), embedded clickable Table of Contents (`Índice General`), hierarchical PDF sidebar bookmarks (`Document Outlines` with `PageMode = /UseOutlines`), dark-navy gradient section banners (`#0f172a` to `#1e3a8a`), slate tables, callout boxes, dark `#0f172a` code/tree blocks, and crisp page footers.
- Author complete, codebase-grounded Spanish technical documentation (retaining exact English code/symbol names) covering:
  - Executive project summary and global architecture (contract-first OpenAPI 3.1, multirepo boundaries, 3 deployment tiers).
  - Full project folder tree across `docketeer-store`, `docketeer-backend`, and `docketeer-frontend` with file/directory responsibilities.
  - Hexagonal architecture detailing all 9 Ports (`app/ports/`), 15 Adapters (`app/adapters/`), `provider_factory`, and 4 domain services (`app/services/`).
  - Domain Pydantic models (`app/models/`), PostgreSQL/Alembic schema (`app/db/`), 7-stage document lifecycle, SHA-256 deduplication, and all 10 `/api/v1` + SSE contracts.
  - Two-pool asynchronous ingestion workers (`worker-parse` / `worker-embed`, `StreamWorker`, `XAUTOCLAIM`, locks, DLQ) and hybrid RAG retrieval (`Qdrant RRF` + reranking + grounded citations).
  - React 19 frontend architecture (`openapi-typescript`, TanStack Query, SSE streaming, hardened Nginx reverse proxy).
  - Multi-tier infrastructure & production hardening (Dev CPU, On-Prem RTX 5090 vLLM/Infinity, AWS EKS + Bedrock + IRSA + Helm v3 + KEDA, ASGI middleware, Redis rate limiting, `/healthz`, `/metrics`).
  - Complete dependency and tech-stack inventory across backend, frontend, and infrastructure.
  - Clean embedded SVG vector architecture diagrams (global system topology, hexagonal ports & adapters, two-pool ingestion & hybrid RAG flow, and Kubernetes/KEDA deployment topology).

## Capabilities

### New Capabilities
- `technical-architecture-documentation`: Reproducible generation and validation of the Spanish technical architecture manual at `docketeer-store/docs/doc-technical.pdf`, complete with cover/resume, embedded clickable TOC, PDF client sidebar outlines, multirepo folder trees, hexagonal ports/adapters/models/infra coverage, dependency matrices, and embedded vector diagrams.

### Modified Capabilities
- None (no runtime application code, OpenAPI contract, or Kubernetes manifests are modified).

## Impact

- **`docketeer-store`**: Adds `docs/doc-technical.pdf`, `docs/doc-technical.html`, and `docs/generate_technical_pdf.py` (documentation artifacts only; zero application code).
- **`docketeer-backend` & `docketeer-frontend`**: Read-only inspection only; no modifications.
- **Tooling**: Uses existing local `/usr/bin/google-chrome`, system `python3` + `pypdf`, and `pdfinfo` for compilation and automated verification (page count, bookmarks/outlines, text extraction, and visual inspection).
