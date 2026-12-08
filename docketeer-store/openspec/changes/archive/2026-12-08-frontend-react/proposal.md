# Proposal

## Why

The Docketeer backend now supports the entire private RAG lifecycle (collections, multi-file ingestion, Docling OCR/chunking, Qdrant hybrid indexing, real-time SSE pipeline updates, and streaming cited answers), but users can only interact with it via cURL. Bootstrapping `docketeer-frontend` with React, strict TypeScript, contract-generated API types, real-time ingestion monitoring, and a streaming chat workspace with verifiable citations delivers a complete, usable private RAG product.

## What Changes

- Bootstrap the `docketeer-frontend` repository (`/home/miguel/git/docketeer/docketeer-frontend`) with React 19 + TypeScript strict + Vite + Tailwind CSS + TanStack Query + Vitest + Testing Library.
- Generate strict TypeScript API types directly from `../docketeer-store/contracts/openapi.yaml` via `openapi-typescript` (`npm run generate:types`) and build a typed API client (`src/api/`) covering collections, documents, live pipeline SSE (`/api/v1/events` with `Last-Event-ID` reconnect), streaming RAG queries (`POST /api/v1/query` via Fetch `ReadableStream` SSE parser + `AbortController`), and system health (`GET /api/v1/health`).
- Build the responsive two-area web workspace:
  - **Navigation & Collection Sidebar**: Collection switcher (`default` + custom collections), inline collection creation (`POST /api/v1/collections`), and live system health pill with expandable 7-dependency diagnostics drawer (`postgres`, `redis`, `s3`, `qdrant`, `llm`, `embeddings`, `reranker`).
  - **Document Library & Live Ingestion View**: Multi-file drag-and-drop uploader (enforcing `x-limits` up to 10 files / 50 MiB and supported extensions before upload, highlighting deduplicated files), live SSE-driven status & progress bars across all 7 stages (`queued -> parsing -> chunking -> embedding -> indexing -> ready | failed`), search/status filter bar, cursor "Load more" pagination, document selection checkboxes for scoped querying, and confirmed deletion (`DELETE /api/v1/documents/{id}`).
  - **RAG Chat & Verifiable Citations View**: Multi-turn streaming chat scoped to the active collection (and optionally selected documents), real-time `sources` + `token` + `done`/`error` rendering, stop-streaming control, and interactive citation cards/drawer showing `filename`, `page_number`, `section`, `score`, and `excerpt` linked to inline `[1]`, `[2]` references.
- Package `docketeer-frontend` with a production multi-stage `Dockerfile` (Node builder -> unprivileged `nginxinc/nginx-unprivileged:1.27-alpine`), an Nginx reverse proxy (`nginx.conf`) forwarding `/api/` to the backend with `proxy_buffering off` and long read timeouts for SSE streams, and a `docker-compose.yml` / `.env.example` / `README.md` for standalone or integrated local startup.
- **Out of scope**: Authentication/RBAC login flows (deferred to enterprise hardening), RTX 5090 GPU profiles / AWS Bedrock (Change 07), and Kubernetes/Helm/KEDA deployment manifests (Change 08). `contracts/openapi.yaml` is NOT modified.

## Capabilities

### New Capabilities
- `frontend-contract-and-shell`: Contract-generated TypeScript API types from `contracts/openapi.yaml`, typed HTTP/SSE client, collection switcher and creation workflow, live 7-dependency health indicator, and SSE-safe Nginx reverse proxy packaging.
- `document-library-ui`: Multi-file drag-and-drop ingestion uploader with client-side limit validation and deduplication feedback, real-time SSE pipeline status/progress tracking, searchable cursor-paginated document list, and confirmed document deletion.
- `rag-chat-and-citations-ui`: Streaming multi-turn RAG chat interface with collection and document-subset scoping, incremental token rendering with abort support, verifiable `SourceCitation` inspection, and structured pre-stream/mid-stream error display.

### Modified Capabilities
<!-- No existing capabilities in openspec/specs/ are modified; contracts/openapi.yaml stays unchanged. -->

## Impact

- **Repository (`docketeer-store`)**: Adds OpenSpec planning artifacts under `openspec/changes/frontend-react/`.
- **Repository (`docketeer-frontend`)**: Scaffolds the complete React + Vite + TypeScript + Tailwind + TanStack Query + Vitest application, generated OpenAPI types (`src/api/schema.d.ts`), Nginx reverse proxy config, multi-stage `Dockerfile`, `docker-compose.yml`, and automated component/client tests.
- **Runtime**: Delivers the browser UI on `http://localhost:3000` (Nginx container) or `http://localhost:5173` (Vite dev server proxying `/api` to `http://localhost:8000`) with zero SSE buffering.
