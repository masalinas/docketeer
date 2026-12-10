import { ApiError, parseApiError } from "./client";
import { iterateSseFrames } from "./sse";
import type {
  QueryDoneEvent,
  QueryErrorEvent,
  QueryRequest,
  QuerySourcesEvent,
  QueryTokenEvent,
} from "./types";

export interface StreamRagQueryCallbacks {
  onSources: (event: QuerySourcesEvent) => void;
  onToken: (event: QueryTokenEvent) => void;
  onDone: (event: QueryDoneEvent) => void;
  onError: (event: QueryErrorEvent) => void;
  signal?: AbortSignal;
}

/**
 * Executes POST /api/v1/query with stream=true and dispatches ordered SSE events:
 * `sources` -> `token`* -> `done` | `error`.
 * Pre-stream HTTP errors (404, 422, 429, 503) throw a typed ApiError.
 */
export async function streamRagQuery(
  request: Omit<QueryRequest, "stream" | "chat_id"> & { chat_id?: string | null },
  callbacks: StreamRagQueryCallbacks
): Promise<void> {
  const response = await fetch("/api/v1/query", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ ...request, stream: true }),
    signal: callbacks.signal,
  });

  if (!response.ok) {
    throw await parseApiError(response);
  }

  if (!response.body) {
    throw new ApiError(500, "INTERNAL_ERROR", "Streaming response did not include a readable body.");
  }

  for await (const frame of iterateSseFrames(response.body, callbacks.signal)) {
    let parsed: unknown;
    try {
      parsed = JSON.parse(frame.data);
    } catch {
      continue;
    }

    const eventType =
      frame.event !== "message"
        ? frame.event
        : typeof parsed === "object" && parsed !== null && "event" in parsed
          ? String((parsed as { event: unknown }).event)
          : "";

    if (eventType === "sources") {
      callbacks.onSources(parsed as QuerySourcesEvent);
    } else if (eventType === "token") {
      callbacks.onToken(parsed as QueryTokenEvent);
    } else if (eventType === "done") {
      callbacks.onDone(parsed as QueryDoneEvent);
    } else if (eventType === "error") {
      callbacks.onError(parsed as QueryErrorEvent);
    }
  }
}
