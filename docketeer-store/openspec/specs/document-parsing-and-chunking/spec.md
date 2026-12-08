# document-parsing-and-chunking Specification

## Purpose

Defines local multi-format document parsing with selective OCR routing, structure-aware contextual chunking, durable S3 storage of parsed artifacts, PostgreSQL/SSE lifecycle updates, and hand-off to `stream:embed`.

## Requirements

### Requirement: Multi-format local parsing with selective OCR routing
The parse service SHALL parse all contract-supported formats (`pdf`, `docx`, `pptx`, `txt`, `md`, `png`, `jpg`) locally without external cloud APIs, routing plain text/Markdown through a lightweight path and applying OCR selectively for raster images or PDF pages lacking selectable native text.

#### Scenario: Native-text PDF takes fast path without unnecessary OCR
- **WHEN** a PDF whose pages contain selectable text above the configured density threshold is parsed in `auto` OCR mode
- **THEN** parsing MUST extract text and tables without invoking OCR across every page and record `page_count`

#### Scenario: Scanned PDF or raster image invokes local OCR
- **WHEN** a scanned PDF with pages below the text density threshold or a `.png`/`.jpg` image is parsed in `auto` or `always` OCR mode
- **THEN** local OCR MUST be enabled to extract readable text and emit non-empty chunks

#### Scenario: Empty extraction fails cleanly
- **WHEN** parsing completes with zero non-whitespace text or chunks (e.g., blank image or unreadable scan)
- **THEN** the parse service MUST raise a permanent `PARSER_FAILED` error rather than storing empty artifacts

### Requirement: Structure-aware contextual chunking
The parse service SHALL split extracted content into bounded, structure-aware chunks that preserve heading hierarchies and tables, outputting deterministic `chunk_index`, `page_number` (nullable), `section` breadcrumb (nullable), raw `text`, and heading-enriched `contextualized_text`.

#### Scenario: Chunking a structured multi-section document
- **WHEN** a document containing headings, paragraphs, and tables is chunked
- **THEN** every emitted chunk MUST include sequential `chunk_index` starting at `0`, `document_id`, `collection_id`, `filename`, optional `page_number` and `section`, non-empty `text`, and `contextualized_text` prefixed with document/section context

### Requirement: Durable S3 persistence of parsed artifacts
Before transitioning a document out of the parse stage, the worker SHALL write `parsed/{document_id}/document.md`, `parsed/{document_id}/document.json`, and `parsed/{document_id}/chunks.jsonl` (one JSON chunk record per line) to S3-compatible object storage.

#### Scenario: Storing parsed outputs for decoupled re-indexing
- **WHEN** parsing and chunking succeed for `document_id`
- **THEN** `parsed/{document_id}/document.md`, `parsed/{document_id}/document.json`, and `parsed/{document_id}/chunks.jsonl` MUST exist in S3 and `chunks.jsonl` MUST parse cleanly line-by-line into the exact chunk count stored in PostgreSQL

### Requirement: Lifecycle status transitions, SSE notifications, and embed queue hand-off
During processing, the worker SHALL transition the document through `parsing` -> `chunking` -> `embedding` in PostgreSQL (recording `page_count` and `chunk_count`), emit corresponding `document.status_changed` and `document.progress` SSE events, and enqueue a job on `stream:embed` containing `document_id`, `collection_id`, `chunks_s3_key`, `chunk_count`, and `filename`.

#### Scenario: Successful parse hand-off to stream:embed
- **WHEN** `worker-parse` finishes persisting S3 artifacts for a queued document
- **THEN** PostgreSQL MUST reflect `status: "embedding"`, populated `page_count` and `chunk_count`, SSE subscribers MUST receive `parsing`, `chunking`, and `embedding` status change events, and `stream:embed` MUST receive one job pointing to `parsed/{document_id}/chunks.jsonl`
