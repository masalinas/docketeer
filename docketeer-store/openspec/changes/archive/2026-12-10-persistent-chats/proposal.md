# Proposal

## Why

Currently, `docketeer-frontend` stores only a single in-memory message array per collection (`messagesByCollection` in `App.tsx`), so all conversation threads and verifiable citations disappear on page reload and users cannot maintain, switch between, rename, or revisit multiple past conversations within a collection. Persisting chats and their message histories in PostgreSQL—and surfacing them directly under the active collection in the sidebar with Rename and Delete controls—turns Docketeer into a true multi-thread workspace where users can resume any conversation at any time.

## What Changes

- **Contract-first Chat API (`contracts/openapi.yaml`):**
  - Add a new `chats` tag, `CHAT_NOT_FOUND` to `ErrorCode`, operational bounds under `x-limits.chats`, and five REST endpoints under `/api/v1/chats`:
    - `GET /api/v1/chats` (`listChats`, filtered by `collection_id`, ordered by most recently updated).
    - `POST /api/v1/chats` (`createChat`, creates a persisted chat in a collection).
    - `GET /api/v1/chats/{chat_id}` (`getChat`, returns chat metadata plus full ordered message thread with `SourceCitation`s, `model`, `usage`, and `error`).
    - `PATCH /api/v1/chats/{chat_id}` (`renameChat`, updates the chat title).
    - `DELETE /api/v1/chats/{chat_id}` (`deleteChat`, deletes the chat and cascades all its messages).
  - Extend `QueryRequest` on `POST /api/v1/query` with an optional, non-breaking `chat_id` (`UUID | null`, default `null`) so queries executed inside a persisted chat automatically save both the user prompt and assistant response (including citations, usage, or error) to PostgreSQL.
- **PostgreSQL Persistence & Backend Runtime (`docketeer-backend`):**
  - Add Alembic migration `0002_add_chats_and_chat_messages.py` creating `chats` (FK to `collections.collection_id`) and `chat_messages` (FK to `chats.id` with `ON DELETE CASCADE`) tables and indexes.
  - Add SQLAlchemy ORM models (`ChatORM`, `ChatMessageORM`), repository (`ChatRepository`), Pydantic v2 schemas (`app/models/chats.py`), domain exception (`ChatNotFoundError`), and FastAPI router (`app/api/v1/chats.py`).
  - Update `RagQueryService` to validate `chat_id` against `collection_id`, persist user and assistant turns across both synchronous JSON and SSE streaming modes (using short-lived DB sessions during SSE finalization), and auto-title untitled chats from their first user prompt.
  - Update `tests/test_contract_parity.py` and add comprehensive backend unit/API/streaming persistence tests.
- **Sidebar Chat History & Floating Context Menu (`docketeer-frontend`):**
  - Regenerate TypeScript types from `contracts/openapi.yaml` (`npm run generate:types`), extend `src/api/client.ts` and `src/api/types.ts`, and add TanStack Query hooks (`src/hooks/useChats.ts`).
  - Display persisted chats accumulated directly underneath the active collection in `Sidebar.tsx` (e.g., under `default`), together with a **New chat** action to start a fresh thread.
  - Clicking any chat in the sidebar loads its full message thread via `GET /api/v1/chats/{chat_id}` and resumes the conversation seamlessly (sending `chat_id` on new turns).
  - Add a small right-side action button (`...`) on each sidebar chat item that opens a compact floating popover menu with **only two options**: **Rename** (inline title editing calling `PATCH /api/v1/chats/{chat_id}`) and **Delete** (calling `DELETE /api/v1/chats/{chat_id}`).

## Capabilities

### New Capabilities
- `chats-api`: Persistent multi-thread chat management API (`/api/v1/chats`) backed by PostgreSQL (`chats` and `chat_messages` tables) supporting collection-scoped listing, creation, full-thread retrieval with citations, renaming, and cascading deletion.

### Modified Capabilities
- `rag-query-api`: Add optional `chat_id` field to `QueryRequest` on `POST /api/v1/query` and `CHAT_NOT_FOUND` error mapping when `chat_id` does not exist or does not belong to `collection_id`.
- `rag-generation-and-streaming`: Persist user and assistant turns (content, `SourceCitation`s, `model`, `usage`, optional `error`) and auto-title untitled chats in PostgreSQL when `POST /api/v1/query` is executed with `chat_id` in either JSON or SSE streaming mode.
- `rag-chat-and-citations-ui`: Display persisted chats nested under the active collection in the sidebar with click-to-resume full thread restoration, a **New chat** action, and a right-side floating menu containing strictly **Rename** and **Delete** options.

## Impact

- **`docketeer-store`**: Updates `contracts/openapi.yaml` (new `chats` tag, `CHAT_NOT_FOUND` error code, 5 endpoints, chat schemas, optional `QueryRequest.chat_id`, `x-limits.chats`).
- **`docketeer-backend`**: Adds Alembic migration `0002`, `ChatORM`/`ChatMessageORM`, `ChatRepository`, `ChatNotFoundError`, `app/models/chats.py`, `app/api/v1/chats.py`, `RagQueryService` chat persistence, and updated parity/unit/integration tests.
- **`docketeer-frontend`**: Regenerates `src/api/schema.d.ts`, extends `src/api/client.ts`/`types.ts`, adds `src/hooks/useChats.ts`, updates `Sidebar.tsx`, `ChatWorkspace.tsx`, `App.tsx`, and Vitest/RTL tests.
- **Backward Compatibility**: Non-breaking. Existing stateless `POST /api/v1/query` callers omitting `chat_id` retain identical behavior.
