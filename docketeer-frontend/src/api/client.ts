import type {
  ApiErrorEnvelope,
  ChatCreateRequest,
  ChatDetail,
  ChatListResponse,
  ChatRenameRequest,
  ChatSummary,
  Collection,
  CollectionCreateRequest,
  CollectionListResponse,
  DocumentListResponse,
  DocumentStatus,
  DocumentUploadResponse,
  ErrorCode,
  HealthResponse,
} from "./types";

const API_BASE = "/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly code: ErrorCode;
  readonly details: Record<string, unknown> | null;

  constructor(
    status: number,
    code: ErrorCode,
    message: string,
    details: Record<string, unknown> | null = null
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function parseApiError(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as Partial<ApiErrorEnvelope>;
    if (body && typeof body.code === "string" && typeof body.message === "string") {
      return new ApiError(
        response.status,
        body.code as ErrorCode,
        body.message,
        body.details ?? null
      );
    }
  } catch {
    // Non-JSON upstream response (e.g. proxy 502)
  }
  return new ApiError(
    response.status,
    response.status === 429 ? "RATE_LIMITED" : "INTERNAL_ERROR",
    `Request failed with HTTP ${response.status} ${response.statusText || ""}`.trim()
  );
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    throw await parseApiError(response);
  }
  return (await response.json()) as T;
}

export async function listCollections(): Promise<CollectionListResponse> {
  return fetchJson<CollectionListResponse>(`${API_BASE}/collections`);
}

export async function createCollection(payload: CollectionCreateRequest): Promise<Collection> {
  return fetchJson<Collection>(`${API_BASE}/collections`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function listChats(collectionId: string, limit?: number): Promise<ChatListResponse> {
  const search = new URLSearchParams();
  search.set("collection_id", collectionId);
  if (limit !== undefined) {
    search.set("limit", String(limit));
  }
  return fetchJson<ChatListResponse>(`${API_BASE}/chats?${search.toString()}`);
}

export async function createChat(payload: ChatCreateRequest): Promise<ChatSummary> {
  return fetchJson<ChatSummary>(`${API_BASE}/chats`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function getChat(chatId: string): Promise<ChatDetail> {
  return fetchJson<ChatDetail>(`${API_BASE}/chats/${encodeURIComponent(chatId)}`);
}

export async function renameChat(chatId: string, payload: ChatRenameRequest): Promise<ChatSummary> {
  return fetchJson<ChatSummary>(`${API_BASE}/chats/${encodeURIComponent(chatId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteChat(chatId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/chats/${encodeURIComponent(chatId)}`, {
    method: "DELETE",
  });
  if (!response.ok) {
    throw await parseApiError(response);
  }
}

export interface ListDocumentsParams {
  collectionId: string;
  status?: DocumentStatus | "";
  q?: string;
  cursor?: string | null;
  limit?: number;
}

export async function listDocuments(params: ListDocumentsParams): Promise<DocumentListResponse> {
  const search = new URLSearchParams();
  search.set("collection_id", params.collectionId);
  if (params.status) {
    search.set("status", params.status);
  }
  if (params.q && params.q.trim()) {
    search.set("q", params.q.trim());
  }
  if (params.cursor) {
    search.set("cursor", params.cursor);
  }
  if (params.limit !== undefined) {
    search.set("limit", String(params.limit));
  }
  return fetchJson<DocumentListResponse>(`${API_BASE}/documents?${search.toString()}`);
}

export async function uploadDocuments(
  collectionId: string,
  files: File[]
): Promise<DocumentUploadResponse> {
  const form = new FormData();
  form.append("collection_id", collectionId);
  for (const file of files) {
    form.append("files", file, file.name);
  }
  return fetchJson<DocumentUploadResponse>(`${API_BASE}/documents`, {
    method: "POST",
    body: form,
  });
}

export async function deleteDocument(documentId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/documents/${encodeURIComponent(documentId)}`, {
    method: "DELETE",
  });
  if (!response.ok) {
    throw await parseApiError(response);
  }
}

/**
 * Fetches GET /api/v1/health. Preserves the structured HealthResponse payload even
 * on HTTP 503 Service Unavailable so the UI can display per-dependency diagnostics.
 */
export async function getHealth(): Promise<HealthResponse> {
  const response = await fetch(`${API_BASE}/health`);
  if (response.ok || response.status === 503) {
    try {
      const body = (await response.json()) as HealthResponse;
      if (body && body.dependencies && body.status) {
        return body;
      }
    } catch {
      // Fall through to ApiError if 503 body is not a HealthResponse
    }
  }
  throw await parseApiError(response);
}
