# Tasks

## 1. OpenAPI 3.1 Contract (`docketeer-store`)

- [x] 1.1 Update `docketeer-store/contracts/openapi.yaml` to add the `chats` tag, `CHAT_NOT_FOUND` in `ErrorCode`, `x-limits.chats` (`max_title_length: 200`, `default_limit: 50`, `max_limit: 100`), reusable chat schemas (`ChatSummary`, `ChatCreateRequest`, `ChatRenameRequest`, `ChatListResponse`, `ChatMessage`, `ChatDetail`), optional `chat_id` on `QueryRequest`, and the 5 operations (`listChats`, `createChat`, `getChat`, `renameChat`, `deleteChat`) with realistic examples and unified `Error` responses; verify with OpenAPI 3.1 / Redocly lint (0 errors).

## 2. Backend Persistence, Migrations & Chats API (`docketeer-backend`)

- [x] 2.1 Add `ChatORM` and `ChatMessageORM` to `docketeer-backend/app/db/models.py`, create Alembic migration `docketeer-backend/alembic/versions/0002_add_chats_and_chat_messages.py` (with `chats`, `chat_messages`, indexes, and `ON DELETE CASCADE`), implement `ChatRepository` in `app/db/repositories.py`, and add repository unit tests verifying ordering, sequence assignment, rename, and cascading delete (`uv run pytest tests/test_repositories.py -v`).
- [x] 2.2 Add `CHAT_NOT_FOUND` to `ErrorCode` (`app/models/common.py`), `ChatNotFoundError` (`app/core/exceptions.py`), Pydantic v2 schemas in `app/models/chats.py`, optional `chat_id` on `QueryRequest` (`app/models/query.py`), and FastAPI router `app/api/v1/chats.py` mounted in `app/api/v1/router.py`; update `CORE_SCHEMAS` in `tests/test_contract_parity.py` and add API endpoint tests in `tests/test_api_chats.py` verifying CRUD, validation (422), and 404 handling (`uv run pytest tests/test_contract_parity.py tests/test_api_chats.py -v`).
- [x] 2.3 Update `RagQueryService` (`app/services/rag_query.py`), `app/api/v1/query.py`, and `app/main.py` to validate `chat_id` against `collection_id`, load bounded persisted history when `history` is omitted, persist user and assistant turns (with `sources`, `model`, `usage`, and optional `error`) across both JSON sync and SSE streaming modes using short-lived DB sessions, and auto-title untitled chats from the first user prompt without overwriting custom titles; add unit and E2E streaming persistence tests in `tests/test_api_query.py` and `tests/test_rag_query_service.py` (`uv run ruff check . && uv run mypy app && uv run pytest -v`).

## 3. Frontend Sidebar Chat History & Floating Rename/Delete Menu (`docketeer-frontend`)

- [x] 3.1 Regenerate `docketeer-frontend/src/api/schema.d.ts` from `../docketeer-store/contracts/openapi.yaml` (`npm run generate:types`), expose chat types in `src/api/types.ts`, add typed `listChats`, `createChat`, `getChat`, `renameChat`, and `deleteChat` functions in `src/api/client.ts` (plus `chat_id` forwarding in `src/api/queryStream.ts`), and add client unit tests in `src/api/api.test.ts` (`npm run test -- src/api/api.test.ts`).
- [x] 3.2 Add TanStack Query hooks in `docketeer-frontend/src/hooks/useChats.ts` (`useChats`, `useChatDetail`, `useCreateChat`, `useRenameChat`, `useDeleteChat`) and wire persistent `activeChatId` state, lazy chat creation on first message, full-thread restoration on chat selection, and post-stream cache invalidation in `src/App.tsx` and `src/components/ChatWorkspace.tsx` (replacing `"Clear chat"` with `"New chat"`), verified with tests in `src/components/ChatWorkspace.test.tsx`.
- [x] 3.3 Update `docketeer-frontend/src/components/Sidebar.tsx` to render accumulated persisted chats and a **New chat** button directly underneath the active collection (e.g., `default`), with a small right-side `...` button on each chat row that opens a floating popover menu containing strictly **Rename** (inline title editing with Enter/Save and Escape) and **Delete** (calling `DELETE /api/v1/chats/{chat_id}` and resetting if active), dismissing cleanly on outside click or Escape; add RTL interaction tests in `src/components/Shell.test.tsx` and verify `npm run typecheck && npm run lint && npm run test`.

## 4. End-to-End Integration & Technical Documentation Sync

- [x] 4.1 Verify live end-to-end flow against the Compose stack (`docker compose up -d --build` in backend + frontend): create chats under `default`, reload the browser, click a persisted chat in the sidebar to restore the full thread and continue asking questions, rename it via the floating menu, and delete it cleanly.
- [x] 4.2 Update `docketeer-store/docs/generate_technical_pdf.py` and regenerate `docs/doc-technical.html` and `docs/doc-technical.pdf` to reflect the new `chats` / `chat_messages` schema, `/api/v1/chats` endpoints, and sidebar chat management UI.

## Workflow follow-up

- Archive the change with `/opsx-archive` once implementation, tests, and live verification are complete.
