# Design

## Context

See `proposal.md` (Why) for motivation and `specs/*/spec.md` for normative requirements.

The backend API (`docketeer-backend`) implements all 10 OpenAPI 3.1 endpoints under `/api/v1` defined in `../docketeer-store/contracts/openapi.yaml`. `docketeer-frontend` is a greenfield sibling repository (`/home/miguel/git/docketeer/docketeer-frontend`) running on Node 24 / npm 11 that consumes this contract exclusively through relative `/api/v1/...` paths (proxied by Vite in dev and Nginx in production).

## Goals / Non-Goals

**Goals:**
- Enforce strict compile-time contract adherence via `openapi-typescript` generating `src/api/schema.d.ts` from `../docketeer-store/contracts/openapi.yaml` and zero `any` types (`strict: true`, `noUncheckedIndexedAccess: true`).
- Deliver a clean, focused, high-contrast knowledge-workspace UI (sidebar for collections + scoped documents, tabbed or split-pane Documents & Chat views, live health drawer) using React 19, Tailwind CSS v4, Lucide icons, and TanStack Query v5.
- Handle both SSE protocols robustly in the browser:
  - `GET /api/v1/events`: Fetch-based or `EventSource`-based live stream with automatic reconnect carrying `Last-Event-ID`, patching the TanStack Query document list cache immediately on `document.status_changed` and `document.progress` events.
  - `POST /api/v1/query`: Fetch `ReadableStream` SSE parser supporting arbitrary chunk boundaries, `AbortController` cancellation, and typed `sources` / `token` / `done` / `error` dispatch.
- Package as an unprivileged static Nginx container with SSE-safe reverse proxy rules (`proxy_buffering off`, HTTP/1.1 keepalive, 600s read timeout, `client_max_body_size 512M` for 10x50MiB uploads).

**Non-Goals:**
- Server-side rendering (SSR) or routing frameworks like Next.js (a fast Vite SPA behind Nginx fits private self-hosted deployments cleanly).
- Multi-user authentication/SSO login screens (deferred until enterprise hardening).
- Complex WYSIWYG PDF viewer rendering (grounded excerpt cards with filename, page number, section, and score satisfy citation verification without shipping heavy PDF.js workers).

## Decisions

### 1. Project Stack & Contract Codegen (`package.json`, `tsconfig.json`, `vite.config.ts`)
- **Decision:** Scaffold `docketeer-frontend` with Vite 6 + React 19 + TypeScript 5.8 (`strict: true`, `noUncheckedIndexedAccess: true`), Tailwind CSS 4 (`@tailwindcss/vite`), `@tanstack/react-query` v5, `lucide-react`, `openapi-typescript` v7, Vitest + `@testing-library/react` + `@testing-library/user-event` + `jsdom`, and ESLint 9 flat config.
- **Contract script:** `"generate:types": "openapi-typescript ../docketeer-store/contracts/openapi.yaml -o src/api/schema.d.ts"`. Commit `src/api/schema.d.ts` so `npm run build` and `Dockerfile` builds succeed standalone in CI/Docker without mounting sibling repos, while `npm run generate:types` refreshes it whenever `contracts/openapi.yaml` evolves.
- **Alternatives considered:**
  - *Hand-written TypeScript interfaces*: Prone to silent drift against `contracts/openapi.yaml`.

### 2. Typed HTTP & SSE Client Layer (`src/api/`)
- **Decision:** Keep all network I/O isolated in `src/api/`:
  - `src/api/schema.d.ts`: Generated OpenAPI types.
  - `src/api/types.ts`: Clean exported type aliases (`Collection`, `DocumentSummary`, `DocumentStatus`, `SourceCitation`, `HealthResponse`, `ApiErrorBody`, SSE event types) derived strictly from `components["schemas"]`.
  - `src/api/client.ts`: `ApiError` class wrapping contract `Error` envelopes (`status`, `code`, `message`, `details`), plus typed functions `listCollections`, `createCollection`, `listDocuments`, `uploadDocuments`, `deleteDocument`, and `getHealth`. Note: `getHealth` parses the `HealthResponse` body even on HTTP `503` so the UI displays full dependency diagnostics when unhealthy!
  - `src/api/sse.ts`: Pure reusable incremental SSE frame parser (`parseSseChunk` / `iterateSseFrames(reader)`) handling `\r\n` and `\n`, multi-line `data:`, `id:`, and `event:` fields across arbitrary TCP chunk splits.
  - `src/api/events.ts`: `subscribePipelineEvents({ collectionId, onEvent, onStatusChange })` using `fetch` + `iterateSseFrames` (which allows sending `Last-Event-ID` cleanly across reconnects with exponential backoff 1s -> 15s and clean `AbortController` teardown on collection switch or unmount).
  - `src/api/queryStream.ts`: `streamRagQuery(request, { onSources, onToken, onDone, onError, signal })` sending `POST /api/v1/query`, throwing `ApiError` on non-2xx pre-stream failures (`404`, `429`, `503`), and dispatching `sources`, `token`, `done`, `error` frames on `200 text/event-stream`.
- **Rationale:** Sharing one well-tested SSE frame parser across both `/api/v1/events` and `POST /api/v1/query` eliminates browser `EventSource` limitations (no POST support, opaque error codes, limited header control) and makes unit testing trivial with synthetic `ReadableStream` fixtures.

### 3. State Management & Real-Time Cache Synchronization (`src/hooks/`)
- **Decision:**
  - **Server state** via TanStack Query (`useCollections`, `useCreateCollection`, `useDocumentsInfinite` using `useInfiniteQuery` with `next_cursor`, `useUploadDocuments`, `useDeleteDocument`, `useHealth` polling every 15s).
  - **Real-time pipeline updates** via `usePipelineEvents(activeCollectionId)`:
    - On `document.progress`: patches an in-memory progress map (`Record<documentId, { stage, percent, processed_units, total_units }>`) for smooth real-time progress bars without refetch storms.
    - On `document.status_changed`: optimistically patches the document's `status` and `error` inside the active TanStack Query `documents` infinite cache, and invalidates `["documents", collectionId]` and `["collections"]` when reaching terminal `ready` or `failed` so `chunk_count`, `page_count`, and collection counts stay exact.
  - **Workspace UI state** in React context/state: `activeCollectionId` (default `"default"`), `activeTab` (`"chat" | "documents"`), `selectedDocumentIds` (`string[]`, reset when switching collections or deleting a selected doc), and per-collection chat message history (`ChatTurn[]`) so switching tabs or collections preserves context cleanly.

### 4. Component Architecture (`src/components/`)
- **Layout:** Clean slate/indigo light workspace (professional document-intelligence aesthetic) with:
  - `Sidebar.tsx`: Brand header, Collection switcher list (showing `document_count` pills) + "New collection" button, workspace view navigation (`Chat` / `Documents`), and active document scope chip summary.
  - `Header.tsx`: Active collection title & description, live connection indicator for pipeline SSE, and `HealthBadge.tsx` (green `ok` / amber `degraded` / red `unhealthy`) opening a compact popover/drawer with all 7 dependencies + `latency_ms`.
  - `DocumentUploadZone.tsx`: Drag-and-drop & file picker enforcing `MAX_FILES=10`, `MAX_SIZE=50 MiB`, and supported extensions (`pdf, docx, pptx, txt, md, png, jpg, jpeg`) before upload, displaying upload progress and per-file `queued` vs. `deduplicated` badges.
  - `DocumentTable.tsx`: Search input (`q`), status filter dropdown, checkbox selection for chat scoping, 7-stage color-coded `StatusBadge` + live progress bar (`document.progress`), page/chunk counts, error tooltip on `failed`, confirmed delete button, and "Load more" cursor pagination button.
  - `ChatWorkspace.tsx`: Active scope bar (`Collection: legal` + removable selected document chips + `top_k` selector + "Clear chat"), message thread rendering user bubbles and assistant answers with clickable `[1]`, `[2]` citation chips, live typing cursor + Stop button while streaming, inline error banner for pre-stream/mid-stream errors, and `CitationList.tsx` / `CitationDrawer.tsx` inspecting each `SourceCitation` (`filename`, `page_number`, `section`, `chunk_index`, `score`, `excerpt`).

### 5. Nginx Reverse Proxy & Containerization (`Dockerfile`, `nginx.conf`, `docker-compose.yml`)
- **Decision:**
  - Multi-stage `Dockerfile`: `node:22-alpine` installs deps (`npm ci`) and builds `dist/` (`npm run build`), copied into `nginxinc/nginx-unprivileged:1.27-alpine` listening on port `8080`.
  - `nginx.conf.template` (using Nginx's built-in `envsubst` via `API_UPSTREAM`, default `http://api:8000` or `http://host.docker.internal:8000`):
    - `location /api/`: `proxy_pass ${API_UPSTREAM};`, `proxy_http_version 1.1;`, `proxy_set_header Connection "";`, `proxy_buffering off;`, `proxy_cache off;`, `chunked_transfer_encoding on;`, `proxy_read_timeout 600s;`, `client_max_body_size 512M;`.
    - `location /`: `try_files $uri $uri/ /index.html;` with immutable caching for `/assets/`.
  - Vite dev server (`vite.config.ts`): proxies `/api` to `process.env.VITE_API_PROXY_TARGET ?? "http://localhost:8000"` so local `npm run dev` needs zero CORS changes on the backend.

## Risks / Trade-offs

- **[Nginx buffering breaking real-time SSE token streaming]** → Mitigation: Explicitly set `proxy_buffering off`, `proxy_cache off`, `proxy_http_version 1.1`, `proxy_set_header Connection ""`, and keep backend `X-Accel-Buffering: no` header already implemented in Changes 02 and 05.
- **[Large 10x50MiB multipart uploads hitting Nginx default 1MiB body limit]** → Mitigation: Configure `client_max_body_size 512M` in `nginx.conf.template` and enforce the exact 10-file / 50 MiB per-file `x-limits` client-side before sending.
- **[Keeping `src/api/schema.d.ts` in sync with `docketeer-store/contracts/openapi.yaml`]** → Mitigation: Provide `npm run generate:types` and a Vitest check / CI command verifying `tsc --noEmit` against the generated schema.

## Migration Plan

No backend or schema migration is required.
1. Scaffold `docketeer-frontend` with Vite, React, TypeScript strict, Tailwind, TanStack Query, Vitest, and `openapi-typescript`.
2. Generate `src/api/schema.d.ts` from `../docketeer-store/contracts/openapi.yaml` and implement the typed API + SSE client layer with unit tests.
3. Build shell, collection management, health diagnostics, document library (upload + live SSE + pagination + delete), and streaming RAG chat with verifiable citations + component tests.
4. Add Nginx reverse proxy config, multi-stage `Dockerfile`, `docker-compose.yml`, `.env.example`, and `README.md`, and run `npm run lint`, `npm run typecheck`, `npm test`, and `npm run build`.
