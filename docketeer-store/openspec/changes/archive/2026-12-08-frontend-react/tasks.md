# Tasks

## 1. Frontend Scaffolding, OpenAPI Codegen & Typed API/SSE Layer (`docketeer-frontend`)

- [x] 1.1 `[frontend]` Initialize `/home/miguel/git/docketeer/docketeer-frontend` with Vite 6, React 19, TypeScript strict (`strict: true`, `noUncheckedIndexedAccess: true`), Tailwind CSS 4, TanStack Query v5, `lucide-react`, `openapi-typescript`, ESLint 9, and Vitest + Testing Library + jsdom; configure `/api` dev proxy in `vite.config.ts` and `npm run generate:types` targeting `../docketeer-store/contracts/openapi.yaml`; verify `npm install` and `npm run generate:types` produce `src/api/schema.d.ts` cleanly.
- [x] 1.2 `[frontend]` Implement the typed API & SSE client layer (`src/api/types.ts`, `src/api/client.ts` with `ApiError` and 503-safe `getHealth`, `src/api/sse.ts` incremental SSE frame parser, `src/api/events.ts` `Last-Event-ID` reconnectable `/api/v1/events` subscriber, and `src/api/queryStream.ts` `AbortController`-aware `POST /api/v1/query` streamer); verify unit tests pass (`npm test -- src/api/`).

## 2. Shell, Collections, Health & Document Library UI (`docketeer-frontend`)

- [x] 2.1 `[frontend]` Implement TanStack Query hooks (`src/hooks/useCollections.ts`, `src/hooks/useDocuments.ts`, `src/hooks/useHealth.ts`, `src/hooks/usePipelineEvents.ts` patching live document status/progress into the cache), responsive shell (`src/components/Sidebar.tsx`, `src/components/Header.tsx`, `src/components/CreateCollectionModal.tsx`, `src/components/HealthBadge.tsx` with 7-dependency popover); verify component tests cover collection switching, creation + 409 conflict, and `ok`/`degraded`/`unhealthy` health states (`npm test -- src/components/Shell.test.tsx`).
- [x] 2.2 `[frontend]` Implement Document Library (`src/components/DocumentUploadZone.tsx` with client-side 10-file/50MiB/extension validation and deduplication badges, `src/components/DocumentTable.tsx` with search, status filter, 7-stage status badges, live SSE progress bars, selection checkboxes for chat scoping, cursor "Load more" pagination, and confirmed deletion); verify component tests pass (`npm test -- src/components/DocumentLibrary.test.tsx`).

## 3. Streaming RAG Chat Workspace, Verifiable Citations & Packaging (`docketeer-frontend`)

- [x] 3.1 `[frontend]` Implement RAG Chat & Citations workspace (`src/components/ChatWorkspace.tsx`, `src/components/CitationList.tsx`, `src/App.tsx` integrating Documents + Chat views with shared collection & document-subset scope, multi-turn bounded `history`, incremental SSE token rendering with Stop button, clickable `[1]`, `[2]` source inspection cards, and pre-stream/mid-stream error banners); verify component tests pass (`npm test -- src/components/ChatWorkspace.test.tsx`).
- [x] 3.2 `[frontend]` Add production packaging: SSE-safe `nginx.conf.template` (`proxy_buffering off`, `chunked_transfer_encoding on`, `proxy_read_timeout 600s`, `client_max_body_size 512M`), multi-stage unprivileged `Dockerfile`, `docker-compose.yml`, `.env.example`, `.gitignore`, and `README.md`; verify `docker compose config -q` validates cleanly.
- [x] 3.3 `[frontend]` Run the full frontend quality suite (`npm run generate:types`, `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`) and verify zero errors across contract typegen, strict TypeScript, ESLint, Vitest tests, and production Vite bundle.
