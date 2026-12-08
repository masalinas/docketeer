# Docketeer Frontend

React 19 + strict TypeScript + Vite + Tailwind CSS + TanStack Query web workspace for the **Docketeer** private RAG platform.

## Architecture

- **Contract-first**: All API request, response, SSE, and error types are generated directly from `../docketeer-store/contracts/openapi.yaml` via `openapi-typescript` (`src/api/schema.d.ts`).
- **Real-time Document Library**: Drag-and-drop multi-file uploader (client-side validation for up to 10 files / 50 MiB / supported formats, SHA-256 deduplication badges), live SSE status & progress updates via `GET /api/v1/events` (`Last-Event-ID` reconnect), cursor pagination, document scoping checkboxes, and confirmed deletion.
- **Streaming RAG Chat & Verifiable Citations**: Multi-turn streaming chat via `POST /api/v1/query` (`sources -> token* -> done | error`), Stop button (`AbortController`), collection & document-subset scoping, and interactive `SourceCitation` cards showing filename, page number, section, chunk index, score, and excerpt.
- **System Health Diagnostics**: Live `GET /api/v1/health` indicator (`ok` / `degraded` / `unhealthy`) expanding to show all 7 backend dependencies (`postgres`, `redis`, `s3`, `qdrant`, `embeddings`, `llm`, `reranker`).
- **Hardened SSE-Safe Nginx Reverse Proxy**: Proxies `/api/` with `proxy_buffering off`, HTTP/1.1 keepalive, `chunked_transfer_encoding on`, 600s timeouts, `X-Request-ID` forwarding, and `client_max_body_size 512M`. Exposes a lightweight `GET /healthz` probe (`200 {"status":"ok"}`) without proxying to the backend and attaches defensive security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) with `server_tokens off`.

## Local Development

```bash
npm install
npm run generate:types   # refresh src/api/schema.d.ts from ../docketeer-store/contracts/openapi.yaml
npm run dev              # starts Vite on http://localhost:5173 proxying /api -> http://localhost:8000
```

## Quality Checks & Production Build

```bash
npm run typecheck   # tsc --noEmit (strict + noUncheckedIndexedAccess)
npm run lint        # ESLint 9
npm test            # Vitest + React Testing Library
npm run build       # Type-check + Vite production bundle
```

## Production Container (Docker Compose)

```bash
cp .env.example .env
docker compose up --build -d
# Open http://localhost:3000
```
