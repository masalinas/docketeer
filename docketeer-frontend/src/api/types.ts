import type { components } from "./schema";

type Schemas = components["schemas"];

export type ErrorCode = Schemas["ErrorCode"];
export type ApiErrorEnvelope = Schemas["Error"];
export type DocumentStatus = Schemas["DocumentStatus"];

export type Collection = Schemas["Collection"];
export type CollectionCreateRequest = Schemas["CollectionCreateRequest"];
export type CollectionListResponse = Schemas["CollectionListResponse"];

export type ChatCreateRequest = Schemas["ChatCreateRequest"];
export type ChatRenameRequest = Schemas["ChatRenameRequest"];
export type ChatSummary = Schemas["ChatSummary"];
export type ChatListResponse = Schemas["ChatListResponse"];
export type ChatMessage = Schemas["ChatMessage"];
export type ChatDetail = Schemas["ChatDetail"];

export type DocumentUploadItem = Schemas["DocumentUploadItem"];
export type DocumentUploadResponse = Schemas["DocumentUploadResponse"];
export type DocumentListItem = Schemas["DocumentListItem"];
export type DocumentListResponse = Schemas["DocumentListResponse"];
export type DocumentDetail = Schemas["DocumentDetail"];
export type DocumentStatusResponse = Schemas["DocumentStatusResponse"];

export type DocumentStatusChangedEvent = Schemas["DocumentStatusChangedEvent"];
export type DocumentProgressEvent = Schemas["DocumentProgressEvent"];
export type HeartbeatEvent = Schemas["HeartbeatEvent"];
export type PipelineEvent = Schemas["PipelineEvent"];

export type QueryHistoryMessage = Schemas["QueryHistoryMessage"];
export type QueryRequest = Schemas["QueryRequest"];
export type SourceCitation = Schemas["SourceCitation"];
export type QueryUsage = Schemas["QueryUsage"];
export type QueryResponse = Schemas["QueryResponse"];
export type QuerySourcesEvent = Schemas["QuerySourcesEvent"];
export type QueryTokenEvent = Schemas["QueryTokenEvent"];
export type QueryDoneEvent = Schemas["QueryDoneEvent"];
export type QueryErrorEvent = Schemas["QueryErrorEvent"];
export type QueryStreamEvent = Schemas["QueryStreamEvent"];

export type OverallHealthStatus = Schemas["OverallHealthStatus"];
export type DependencyHealthStatus = Schemas["DependencyHealthStatus"];
export type DependencyHealth = Schemas["DependencyHealth"];
export type HealthResponse = Schemas["HealthResponse"];

// Operational limits aligned with contracts/openapi.yaml x-limits
export const MAX_FILES_PER_REQUEST = 10;
export const MAX_FILE_SIZE_BYTES = 52_428_800; // 50 MiB
export const MAX_HISTORY_TURNS = 20;
export const MAX_CHAT_TITLE_LENGTH = 200;
export const SUPPORTED_EXTENSIONS = [
  "pdf",
  "docx",
  "pptx",
  "txt",
  "md",
  "png",
  "jpg",
  "jpeg",
] as const;

export const DOCUMENT_STATUS_VALUES: readonly DocumentStatus[] = [
  "queued",
  "parsing",
  "chunking",
  "embedding",
  "indexing",
  "ready",
  "failed",
] as const;
