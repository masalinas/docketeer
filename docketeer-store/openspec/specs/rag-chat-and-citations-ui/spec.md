# rag-chat-and-citations-ui Specification

## Purpose

Defines the interactive multi-turn streaming RAG chat workspace, collection and document-subset scoping, incremental SSE token rendering with stop control, verifiable `SourceCitation` inspection, and graceful error presentation.

## Requirements

### Requirement: Scoped multi-turn streaming RAG chat
The chat workspace SHALL submit questions to `POST /api/v1/query` with `stream: true`, `collection_id` set to the active collection, `chat_id` set to the active persisted chat (creating one via `POST /api/v1/chats` first when starting from a fresh draft chat), optional `document_ids` matching the user's selected documents, configurable `top_k`, and bounded conversation `history` from prior turns in the active thread.

#### Scenario: Streaming retrieved sources and incremental answer tokens
- **WHEN** a user submits a question from a new draft chat or an existing chat and the backend streams `sources`, multiple `token` events, and a terminal `done` event
- **THEN** the UI MUST ensure a persisted `chat_id` exists in the active collection, display retrieved source citations as soon as `sources` arrives, append each `token.delta` incrementally, render completion metadata on `done`, and refresh the sidebar chat list

#### Scenario: Stopping an active response stream
- **WHEN** a user clicks the Stop button while tokens are streaming
- **THEN** the UI MUST abort the underlying HTTP request immediately, preserve all tokens already rendered, and re-enable the message composer

### Requirement: Verifiable SourceCitation cards and inspector
Every assistant message with supporting sources SHALL render clickable numbered citation badges (`[1]`, `[2]`, ...) and citation cards displaying `filename`, optional `page_number`, optional `section`, relevance `score`, and the grounded `excerpt` so users can verify every claim.

#### Scenario: Inspecting a cited source excerpt
- **WHEN** a user clicks a citation badge or source card on an assistant answer
- **THEN** the UI MUST highlight or expand that source showing its full `excerpt`, `filename`, `page_number`, `section`, `chunk_index`, and relevance `score`

### Requirement: Structured pre-stream and mid-stream error presentation
The chat workspace SHALL surface backend contract `Error` envelopes clearly both when `POST /api/v1/query` fails before streaming (e.g., `404`, `429`, `503`) and when an `error` SSE event arrives mid-stream, preserving any partial tokens already received.

#### Scenario: Handling a mid-stream LLM error event
- **WHEN** the backend emits an `error` SSE event after streaming partial tokens
- **THEN** the assistant message MUST retain the partial tokens received so far and display an inline error banner with the contract error code and message

### Requirement: Sidebar persisted chat history under active collection
The sidebar SHALL accumulate and display all persisted chats belonging to the active collection directly underneath that active collection entry (e.g., under `default`), together with a **New chat** button, allowing the user to click any chat at any time to restore its full persisted thread and continue the conversation.

#### Scenario: Viewing persisted chats nested beneath the active collection
- **WHEN** a user views or switches to an active collection in the sidebar (such as `"default"`)
- **THEN** the sidebar MUST fetch `GET /api/v1/chats?collection_id=<active>` and render the accumulated chats directly below that active collection item ordered by most recently updated first

#### Scenario: Restoring a past chat on click and continuing the thread
- **WHEN** a user clicks a chat entry in the sidebar
- **THEN** the UI MUST fetch `GET /api/v1/chats/{chat_id}`, switch to the RAG Chat view if currently on Documents, display the full historical message list including clickable `SourceCitation` cards, and attach that `chat_id` to any subsequent questions sent in the composer

#### Scenario: Starting a new chat
- **WHEN** a user clicks the **New chat** button in the sidebar (or chat workspace)
- **THEN** the UI MUST clear the active `chat_id` and open an empty draft chat workspace in the active collection without deleting any previously persisted chats

### Requirement: Floating chat item menu with Rename and Delete actions
Each persisted chat item in the sidebar SHALL provide a small right-side action trigger button that opens a floating popover menu containing strictly two options—**Rename** and **Delete**—and no additional actions.

#### Scenario: Opening the floating menu and renaming a chat
- **WHEN** a user clicks the right-side action button on a sidebar chat item and selects **Rename**
- **THEN** the menu MUST expose only **Rename** and **Delete**, selecting **Rename** MUST allow editing the chat title inline (confirming with Enter/Save or cancelling with Escape), and submitting MUST call `PATCH /api/v1/chats/{chat_id}` and update the title in the sidebar

#### Scenario: Deleting a chat from the floating menu
- **WHEN** a user clicks the right-side action button on a sidebar chat item and selects **Delete**
- **THEN** the UI MUST call `DELETE /api/v1/chats/{chat_id}`, remove the chat from the sidebar list, and if that chat was currently open, reset the chat workspace to an empty new-chat state

#### Scenario: Dismissing the floating menu cleanly
- **WHEN** the floating menu is open and the user clicks outside the menu, presses Escape, or opens the menu on another chat item
- **THEN** the previously open floating menu MUST close immediately without triggering navigation or mutations
