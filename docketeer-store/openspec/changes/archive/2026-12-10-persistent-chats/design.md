# Design

## Context

See `proposal.md` for motivation and `specs/*/spec.md` for normative behavior.

Currently:
- `docketeer-backend` persists `collections` and `documents` in PostgreSQL via SQLAlchemy 2.0 async ORM (`app/db/models.py`) and Alembic (`0001_initial_collections_and_documents.py`). `POST /api/v1/query` (`app/api/v1/query.py`, `app/services/rag_query.py`) is completely stateless and receives client-side `history` only.
- `docketeer-frontend` stores chat messages in React state (`messagesByCollection: Record<string, ChatMessageItem[]>` in `src/App.tsx`). `Sidebar.tsx` lists navigation tabs (`RAG Chat`, `Documents`) and `Collections`, with no persisted chat list or per-chat actions.
- `docketeer-store/contracts/openapi.yaml` is enforced by `docketeer-backend/tests/test_contract_parity.py` and consumed by `docketeer-frontend` via `openapi-typescript`.

## Goals / Non-Goals

**Goals:**
- Persist multi-thread RAG chats and complete turn provenance (`SourceCitation[]`, `model`, `usage`, `error`) in PostgreSQL under each `collection_id`.
- Maintain 100% backward compatibility for existing stateless `POST /api/v1/query` requests without `chat_id`.
- Avoid holding a PostgreSQL connection open during long-running SSE LLM streams by using short-lived sessions around persistence boundaries.
- Render persisted chats nested directly beneath the active collection in `Sidebar.tsx`, with click-to-resume full thread restoration and a compact right-side floating menu containing strictly **Rename** and **Delete**.

**Non-Goals:**
- User authentication or per-user chat ownership (consistent with Docketeer v1's unauthenticated collection-scoped workspace).
- Extra floating-menu actions (no Pin, Share, Archive, Export, or branching).
- Storing document scope selection (`document_ids`) per chat in PostgreSQL (scope selection remains a workspace filter on the client).
- Full-text search across chat history or cursor pagination beyond simple bounded listing (`limit` default 50, max 100).

## Decisions

### 1. Relational Schema (`chats` & `chat_messages`, Alembic `0002_add_chats_and_chat_messages.py`)
- **Decision:** Add two tables in PostgreSQL (SQLite-compatible via `JSON().with_variant(JSONB, "postgresql")` matching `DocumentORM.error_json` so offline `aiosqlite` tests continue running identically):
  - **`chats`**:
    - `id: UUID` (PK)
    - `collection_id: String(63)` (`FK -> collections.collection_id ON DELETE RESTRICT`, indexed)
    - `title: String(200)` (default `"New chat"`, non-null)
    - `is_title_custom: Boolean` (default `False`, tracks whether the user explicitly named/renamed the chat so first-message auto-titling never overwrites custom titles)
    - `created_at: DateTime(timezone=True)`
    - `updated_at: DateTime(timezone=True)`
    - Composite index: `ix_chats_collection_updated_id` on `(collection_id, updated_at, id)` for fast active-collection sidebar listing.
  - **`chat_messages`**:
    - `id: UUID` (PK)
    - `chat_id: UUID` (`FK -> chats.id ON DELETE CASCADE`, indexed)
    - `sequence: Integer` (monotonically increasing per chat: 1, 2, 3... ensuring deterministic ordering even when user+assistant rows share the same millisecond timestamp)
    - `role: String(16)` (`"user"` | `"assistant"`)
    - `content: Text` (non-null, allows `""` on error-only assistant turns)
    - `sources_json: JSON/JSONB` (nullable; stores serialized `list[SourceCitation]` for assistant turns)
    - `model: String(128)` (nullable)
    - `usage_json: JSON/JSONB` (nullable; stores serialized `QueryUsage`)
    - `error_json: JSON/JSONB` (nullable; stores serialized `Error`)
    - `created_at: DateTime(timezone=True)`
    - Composite unique index: `uq_chat_messages_chat_sequence` on `(chat_id, sequence)`.
- **Rationale:** Storing `sources_json`, `usage_json`, and `error_json` as JSONB preserves exact `SourceCitation` snapshots even if a source document is later re-indexed or deleted, while `ON DELETE CASCADE` guarantees clean atomic deletion of a chat and its entire history.
- **Alternatives considered:**
  - *Single JSONB messages blob on `chats`*: Simpler migration, but hurts append performance, complicates concurrent writes, and prevents clean per-message IDs.

### 2. Short-Lived DB Sessions for SSE Turn Persistence (`RagQueryService`)
- **Decision:** Inject `session_factory: async_sessionmaker[AsyncSession]` into `RagQueryService` (alongside existing dependencies in `app/main.py` lifespan) or pass `session_factory` to `stream_events(...)`:
  1. In `prepare_query(session, payload)` (runs before SSE headers are sent):
     - Validate `collection_id` exists (`404 COLLECTION_NOT_FOUND`).
     - If `payload.chat_id` is set: verify chat exists and `chat.collection_id == payload.collection_id` (`404 CHAT_NOT_FOUND` otherwise).
     - If `payload.chat_id` is set and `payload.history` is empty: load up to the latest `MAX_HISTORY_TURNS` (20) persisted user/assistant turns from `ChatRepository` as fallback history.
     - Run hybrid retrieval + reranking as before.
  2. Before yielding SSE events (or inside `execute_sync`):
     - Persist the `user` message row (`sequence = next_seq`), auto-title the chat if `not chat.is_title_custom` and this is the first message (first 80 chars trimmed cleanly on word boundary), and commit.
  3. During `stream_events(prepared)` (streaming phase):
     - Hold **no** DB connection while awaiting LLM tokens.
     - Accumulate `"".join(deltas)` in memory; in a `try / finally` block upon `done`, `error`, or client disconnect (`asyncio.CancelledError` / `GeneratorExit`) when at least some output, sources, or error exists, open a fresh short-lived `AsyncSession` via `session_factory` to persist the `assistant` message row (`content`, `sources_json`, `model`, `usage_json`, `error_json`) and bump `chats.updated_at`.
- **Rationale:** FastAPI closes or holds dependency-injected `get_db_session` across streaming responses in subtle ways; decoupling SSE write-back with a short-lived `session_factory` session prevents connection pool exhaustion under concurrent streaming users and guarantees reliable persistence on `done`, `error`, or client abort.
- **Alternatives considered:**
  - *Keep `get_db_session` open for the entire SSE stream*: Risks saturating PostgreSQL pool connections when many clients stream slow LLM generations concurrently.
  - *Client-side `POST /chats/{id}/messages` after stream ends*: Splits truth between client and server, drops turns if the browser tab closes, and duplicates network round trips.

### 3. OpenAPI 3.1 Contract Shape (`contracts/openapi.yaml`)
- **Decision:** Add tag `chats`, error code `CHAT_NOT_FOUND`, `x-limits.chats` (`max_title_length: 200`, `default_limit: 50`, `max_limit: 100`), schemas (`ChatSummary`, `ChatCreateRequest`, `ChatRenameRequest`, `ChatListResponse`, `ChatMessage`, `ChatDetail`), optional `chat_id` on `QueryRequest`, and 5 operations:
  - `GET /api/v1/chats` (`listChats`, query params `collection_id`, `limit`)
  - `POST /api/v1/chats` (`createChat`, `201`)
  - `GET /api/v1/chats/{chat_id}` (`getChat`, `200` / `404`)
  - `PATCH /api/v1/chats/{chat_id}` (`renameChat`, `200` / `404` / `422`)
  - `DELETE /api/v1/chats/{chat_id}` (`deleteChat`, `204` / `404`)
- **Rationale:** Matches existing `collections` and `documents` conventions (snake_case fields, camelCase `operationId`, reusable `components/responses/*` error envelopes, 100% parity checked by `tests/test_contract_parity.py`).

### 4. Frontend Architecture: Nested Sidebar Chats + Floating Popover Menu
- **Decision:**
  - **TanStack Query Hooks (`src/hooks/useChats.ts`)**:
    - `useChats(collectionId)` (`["chats", collectionId]`) -> `GET /api/v1/chats?collection_id=...`
    - `useChatDetail(chatId)` (`["chat", chatId]`) -> `GET /api/v1/chats/{chat_id}` (enabled when `chatId !== null`)
    - `useCreateChat(collectionId)`, `useRenameChat(collectionId)`, `useDeleteChat(collectionId)` invalidating `["chats", collectionId]` and updating/clearing `["chat", chatId]` cache cleanly.
  - **Active Chat State (`src/App.tsx`)**:
    - Replace in-memory `messagesByCollection` with `activeChatId: string | null` (persisted thread ID or `null` for a fresh draft) plus local streaming overlay messages while a stream is actively in flight (reconciled with `useChatDetail` once `done`/`error` completes and invalidates).
    - Switching `activeCollectionId` resets `activeChatId` to `null` (clean draft for the newly selected collection, with that collection's saved chats immediately displayed underneath it in the sidebar).
    - Starting from a draft (`activeChatId === null`), submitting the first message lazily calls `POST /api/v1/chats` to obtain `chat_id`, selects it as `activeChatId`, and immediately streams `POST /api/v1/query` with that `chat_id`. This avoids creating empty untitled chats in PostgreSQL whenever a user simply clicks **New chat** without sending a question.
  - **Sidebar Placement & Floating Context Menu (`src/components/Sidebar.tsx`)**:
    - Inside the `Collections` list, immediately beneath the active collection button (e.g., `default`), render an indented chats sub-list container with:
      - A compact **+ New chat** button at the top of the nested list.
      - Scrollable list of `chats` for `activeCollectionId`. Clicking a chat row selects `chat_id`, switches `activeTab` to `"chat"`, and restores the full thread.
      - On the right side of each chat row, a subtle `...` (`MoreHorizontal`) icon button (visible on row hover, focus-within, or when that row's menu is open).
      - Clicking `...` opens a compact floating popover menu anchored beside the button (closed on outside click, `Escape`, or opening another row's menu) containing **strictly two menu items**:
        1. **Rename** (with `Pencil` icon): switches that row's label into a focused inline `<input>` pre-filled with the current title (`Enter` or blur/save calls `PATCH /api/v1/chats/{chat_id}`; `Escape` cancels without mutation).
        2. **Delete** (with `Trash2` icon, rose/danger accent): calls `DELETE /api/v1/chats/{chat_id}`; if the deleted chat is currently open, resets `activeChatId` to `null` and clears the composer view.
    - Replace the legacy `"Clear chat"` button in `ChatWorkspace.tsx` with a `"New chat"` button (so users don't confuse clearing local state with deleting a persisted thread).
- **Rationale:** Nesting chats directly under the active collection keeps multi-collection isolation visually obvious (the user immediately sees which collection owns those chats), while keeping the floating menu focused strictly on Rename and Delete keeps the UI uncluttered and matches the requested interaction model.

## Risks / Trade-offs

- **[Risk] Concurrent SSE streaming and TanStack Query refetch overwriting in-flight streamed tokens** → Mitigation: Pause/defer `useChatDetail` hydration onto active display state while `isStreaming === true`, and only invalidate `["chats", collectionId]` and `["chat", chatId]` inside `onDone`/`onError`/abort finalization after the server finishes persisting.
- **[Risk] Client disconnects mid-stream (`Stop` button) before `done` fires** → Mitigation: Handle `asyncio.CancelledError` / generator close in `stream_events` using `asyncio.shield` around a short persistence coroutine (when non-empty tokens were already emitted) so interrupted turns are still saved cleanly without blocking shutdown.
- **[Risk] Sidebar overflow clipping the floating popover menu** → Mitigation: Render the floating menu using fixed/portal positioning calculated from the trigger button's `getBoundingClientRect()` (or ensure proper z-index outside `overflow-y-auto` clipping) so the menu is never cut off at the bottom or right edge of the sidebar.
- **[Risk] SQLite test suite compatibility (`aiosqlite`) with PostgreSQL `JSONB` and `ON DELETE CASCADE`** → Mitigation: Use `JSON().with_variant(JSONB, "postgresql")` and enable `PRAGMA foreign_keys=ON` in SQLite test fixtures (and verify cascade behavior explicitly in `tests/test_chats.py`).

## Migration Plan

1. Update `docketeer-store/contracts/openapi.yaml` and validate with OpenAPI 3.1 / Redocly lint.
2. Apply Alembic migration `0002_add_chats_and_chat_messages.py` automatically on startup (`alembic upgrade head` in Docker Compose and Kubernetes Helm pre-upgrade hook `job-migrations.yaml`).
3. Rollback: `alembic downgrade 0001_initial` drops `chat_messages` and `chats` cleanly without touching `collections` or `documents`.
