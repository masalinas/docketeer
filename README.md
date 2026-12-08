# Docketeer

**A Private, Horizontally Scalable RAG Platform**

This workspace organizes **Docketeer** as a three-repository **multirepo** structured around **OpenSpec** for spec-driven, contract-first development with AI coding agents.

## Multirepo Architecture

```text
docketeer/
├── docketeer-store/      # OpenSpec store, shared OpenAPI contract, agent workflows & Helm delivery
├── docketeer-backend/    # Python 3.12 / FastAPI RAG API + async parse & embed worker pools
└── docketeer-frontend/   # React 19 / TypeScript / Vite web workspace + SSE-safe Nginx proxy
```

| Repository | Responsibility | Key Stack / Contents |
| --- | --- | --- |
| **[`docketeer-store`](./docketeer-store/)** | Central **OpenSpec store** and single source of truth (**no application code**). Coordinates cross-repo changes for AI agents. | `openspec/` (specs, config, change history), `.openspec-store/`, `.agents/` (skills & workflows), `contracts/openapi.yaml`, `delivery/` (Helm + KEDA), `docs/` |
| **[`docketeer-backend`](./docketeer-backend/README.md)** | Ingestion API, hybrid RAG retrieval, SSE streaming, and two scalable worker pools (`worker-parse`, `worker-embed`). | Python 3.12 (`uv`), FastAPI, PostgreSQL 16, Valkey/Redis 7 Streams, SeaweedFS/S3, Qdrant, Docling, Hexagonal LLM/Embedding/Reranker adapters (Ollama, vLLM/Infinity, AWS Bedrock) |
| **[`docketeer-frontend`](./docketeer-frontend/README.md)** | Real-time document library, streaming RAG chat with verifiable source citations, and health diagnostics UI. | React 19, strict TypeScript, Vite, Tailwind CSS, TanStack Query, `openapi-typescript`, Nginx |

## Spec-Driven Development with OpenSpec & Agents

Instead of scattering specifications across individual repositories, Docketeer centralizes all architectural context, API contracts, and change artifacts inside **`docketeer-store`**:

1. **Shared Agent Context (`openspec/config.yaml` & `openspec/specs/`)**
   Defines the multirepo layout, architectural constraints, and canonical domain specifications so any AI agent has a consistent view across backend, frontend, and deployment manifests.
2. **Contract-First Synchronization (`contracts/openapi.yaml`)**
   Acts as the single source of truth for all HTTP and SSE endpoints:
   - `docketeer-backend` enforces schema compliance via contract parity tests (`tests/test_contract_parity.py`).
   - `docketeer-frontend` generates strict TypeScript API types directly from the same contract (`npm run generate:types`).
3. **Agent Skills & Workflows (`docketeer-store/.agents/`)**
   Provides standardized OpenSpec workflows (`opsx-explore`, `opsx-propose`, `opsx-apply`, `opsx-update`, `opsx-sync`, `opsx-archive`) that guide agents through an incremental change lifecycle:
   - **Explore** → investigate requirements and codebase impact.
   - **Propose** → draft change proposals, designs, specs, and task lists inside `docketeer-store/openspec/changes/`.
   - **Apply** → implement tasks across `docketeer-backend`, `docketeer-frontend`, and `docketeer-store/delivery/`.
   - **Sync & Archive** → merge finalized specs into `docketeer-store/openspec/specs/` and archive the completed change.

## Getting Started

Each repository includes its own setup and run instructions:

- **Backend (API, workers & local stack):** see [`docketeer-backend/README.md`](./docketeer-backend/README.md)
- **Frontend (Vite dev server & Nginx container):** see [`docketeer-frontend/README.md`](./docketeer-frontend/README.md)
- **Kubernetes & KEDA Deployment (EKS / On-Prem GPU):** see [`docketeer-store/delivery/README.md`](./docketeer-store/delivery/README.md)
