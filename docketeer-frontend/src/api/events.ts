import { iterateSseFrames } from "./sse";
import type {
  DocumentProgressEvent,
  DocumentStatusChangedEvent,
  HeartbeatEvent,
  PipelineEvent,
} from "./types";

export type PipelineConnectionState = "connecting" | "connected" | "reconnecting" | "disconnected";

export interface SubscribePipelineEventsOptions {
  collectionId: string;
  onEvent: (event: PipelineEvent) => void;
  onConnectionStateChange?: (state: PipelineConnectionState) => void;
  initialBackoffMs?: number;
  maxBackoffMs?: number;
}

/**
 * Subscribes to GET /api/v1/events?collection_id=... via fetch SSE with automatic
 * exponential-backoff reconnection and Last-Event-ID replay.
 * Returns a cleanup function that aborts the active connection and stops retries.
 */
export function subscribePipelineEvents(options: SubscribePipelineEventsOptions): () => void {
  const {
    collectionId,
    onEvent,
    onConnectionStateChange,
    initialBackoffMs = 1000,
    maxBackoffMs = 15_000,
  } = options;

  let stopped = false;
  let lastEventId: string | undefined;
  let backoffMs = initialBackoffMs;
  let activeController: AbortController | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

  const scheduleReconnect = () => {
    if (stopped) {
      return;
    }
    onConnectionStateChange?.("reconnecting");
    const delay = backoffMs;
    backoffMs = Math.min(maxBackoffMs, backoffMs * 2);
    retryTimer = setTimeout(() => {
      retryTimer = null;
      void connect();
    }, delay);
  };

  const connect = async () => {
    if (stopped) {
      return;
    }
    activeController = new AbortController();
    onConnectionStateChange?.(lastEventId ? "reconnecting" : "connecting");

    const headers: Record<string, string> = {
      Accept: "text/event-stream",
    };
    if (lastEventId) {
      headers["Last-Event-ID"] = lastEventId;
    }

    const url = `/api/v1/events?collection_id=${encodeURIComponent(collectionId)}`;
    try {
      const response = await fetch(url, {
        method: "GET",
        headers,
        signal: activeController.signal,
      });

      if (!response.ok || !response.body) {
        scheduleReconnect();
        return;
      }

      backoffMs = initialBackoffMs;
      onConnectionStateChange?.("connected");

      for await (const frame of iterateSseFrames(response.body, activeController.signal)) {
        if (stopped) {
          break;
        }
        if (frame.id) {
          lastEventId = frame.id;
        }
        try {
          const parsed = JSON.parse(frame.data) as PipelineEvent;
          if (
            frame.event === "document.status_changed" ||
            parsed.event === "document.status_changed"
          ) {
            onEvent(parsed as DocumentStatusChangedEvent);
          } else if (
            frame.event === "document.progress" ||
            parsed.event === "document.progress"
          ) {
            onEvent(parsed as DocumentProgressEvent);
          } else if (frame.event === "heartbeat" || parsed.event === "heartbeat") {
            onEvent(parsed as HeartbeatEvent);
          }
        } catch {
          // Ignore malformed event payload without breaking stream
        }
      }

      if (!stopped) {
        scheduleReconnect();
      }
    } catch {
      if (!stopped) {
        scheduleReconnect();
      }
    }
  };

  void connect();

  return () => {
    stopped = true;
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    activeController?.abort();
    activeController = null;
    onConnectionStateChange?.("disconnected");
  };
}
