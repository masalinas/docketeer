# document-library-ui Specification

## Purpose

Defines the browser document management experience: multi-file drag-and-drop upload with client-side limit checks and deduplication feedback, real-time SSE ingestion status/progress updates, filterable cursor-paginated listing, and confirmed deletion.

## Requirements

### Requirement: Multi-file drag-and-drop upload with client-side validation
The document library SHALL allow selecting or dropping up to 10 supported files (`.pdf`, `.docx`, `.pptx`, `.txt`, `.md`, `.png`, `.jpg`, `.jpeg`, each up to 50 MiB) into the active collection via `POST /api/v1/documents`, rejecting invalid files client-side before sending and reporting per-file deduplication results from the `202 Accepted` response.

#### Scenario: Uploading valid files including a duplicate
- **WHEN** a user drops two valid files where the backend marks one with `deduplicated: true`
- **THEN** the UI MUST upload via `POST /api/v1/documents`, show clear feedback distinguishing newly queued vs. deduplicated files, and refresh the active collection's document list

#### Scenario: Rejecting unsupported file types or oversized batches before upload
- **WHEN** a user selects more than 10 files, a file larger than 50 MiB, or an unsupported extension such as `.exe`
- **THEN** the UI MUST display a clear validation message and MUST NOT submit the invalid request to the backend

### Requirement: Real-time SSE pipeline status and progress tracking
The document library SHALL subscribe to `GET /api/v1/events?collection_id=<active>` and update document lifecycle badges (`queued`, `parsing`, `chunking`, `embedding`, `indexing`, `ready`, `failed`) and per-stage progress indicators in real time, reconnecting automatically with `Last-Event-ID` on transient network drops.

#### Scenario: Receiving live status and progress SSE events
- **WHEN** the backend emits `document.progress` and `document.status_changed` events (`parsing` -> `embedding` -> `ready`) for a document in the active collection
- **THEN** the document row MUST reflect the updated stage, progress percentage, and terminal `ready` or `failed` error detail without requiring a manual page reload

### Requirement: Searchable cursor-paginated document table and confirmed deletion
The document library SHALL list documents via `GET /api/v1/documents` with search (`q`), status filter, cursor-based "Load more" pagination, selection checkboxes for scoping chat queries to specific documents, and a confirmed delete action calling `DELETE /api/v1/documents/{document_id}`.

#### Scenario: Filtering, paginating, and deleting a document
- **WHEN** a user searches by filename, loads the next page using `next_cursor`, and confirms deletion of a document
- **THEN** the UI MUST call `DELETE /api/v1/documents/{document_id}`, remove the document from the list, and clear it from any active chat document scope selection
