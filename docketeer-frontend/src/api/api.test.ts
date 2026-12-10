import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createChat,
  deleteChat,
  getChat,
  getHealth,
  listChats,
  listDocuments,
  renameChat,
  uploadDocuments,
} from "./client";
import { subscribePipelineEvents } from "./events";
import { streamRagQuery } from "./queryStream";
import { iterateSseFrames } from "./sse";
import type { PipelineEvent } from "./types";

function streamFromChunks(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

describe("SSE frame parser", () => {
  it("parses frames split across arbitrary chunk boundaries and CRLF endings", async () => {
    const stream = streamFromChunks([
      "id: 1-0\r\nevent: document.pro",
      'gress\r\ndata: {"event":"document.progress","percent":50}\r\n\r\n',
      ': keepalive comment\n\nevent: done\ndata: {"ok":true}\n\n',
    ]);

    const frames = [];
    for await (const frame of iterateSseFrames(stream)) {
      frames.push(frame);
    }

    expect(frames).toHaveLength(2);
    expect(frames[0]).toEqual({
      id: "1-0",
      event: "document.progress",
      data: '{"event":"document.progress","percent":50}',
    });
    expect(frames[1]).toEqual({
      event: "done",
      data: '{"ok":true}',
    });
  });
});

describe("REST API client", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("preserves HealthResponse payload on HTTP 503 unhealthy", async () => {
    const unhealthyBody = {
      status: "unhealthy",
      version: "1.0.0",
      timestamp: "2026-12-08T18:00:00Z",
      dependencies: {
        postgres: { status: "ok", latency_ms: 2.1, message: null },
        redis: { status: "ok", latency_ms: 1.0, message: null },
        s3: { status: "ok", latency_ms: 3.4, message: null },
        qdrant: { status: "unavailable", latency_ms: null, message: "Connection refused" },
        llm: { status: "ok", latency_ms: 12.0, message: null },
        embeddings: { status: "ok", latency_ms: 8.5, message: null },
        reranker: { status: "disabled", latency_ms: null, message: "Disabled" },
      },
    };

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify(unhealthyBody), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      })
    );

    const health = await getHealth();
    expect(health.status).toBe("unhealthy");
    expect(health.dependencies.qdrant.status).toBe("unavailable");
  });

  it("throws typed ApiError on 404/409 contract error envelopes", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          code: "COLLECTION_NOT_FOUND",
          message: "Collection 'unknown' does not exist.",
          details: { collection_id: "unknown" },
        }),
        { status: 404, headers: { "Content-Type": "application/json" } }
      )
    );

    await expect(listDocuments({ collectionId: "unknown" })).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      code: "COLLECTION_NOT_FOUND",
    });
  });

  it("sends multipart FormData with collection_id and repeated files fields", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          items: [
            {
              document_id: "3fa85f64-5717-4562-b3fc-2c963f66afa6",
              filename: "policy.md",
              collection_id: "legal",
              status: "queued",
              deduplicated: false,
            },
          ],
        }),
        { status: 202, headers: { "Content-Type": "application/json" } }
      )
    );

    const file = new File(["# Policy"], "policy.md", { type: "text/markdown" });
    const res = await uploadDocuments("legal", [file]);
    expect(res.items).toHaveLength(1);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [, init] = fetchSpy.mock.calls[0]!;
    expect(init?.body).toBeInstanceOf(FormData);
    const fd = init?.body as FormData;
    expect(fd.get("collection_id")).toBe("legal");
    expect(fd.getAll("files")).toHaveLength(1);
  });

  it("supports persistent chat CRUD calls (list, create, get, rename, delete)", async () => {
    const sampleSummary = {
      chat_id: "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
      collection_id: "default",
      title: "Architecture Chat",
      message_count: 0,
      created_at: "2026-12-10T10:00:00Z",
      updated_at: "2026-12-10T10:00:00Z",
    };

    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ items: [sampleSummary] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(sampleSummary), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ...sampleSummary, messages: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ...sampleSummary, title: "Renamed Chat" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    const listed = await listChats("default");
    expect(listed.items).toHaveLength(1);

    const created = await createChat({ collection_id: "default", title: "Architecture Chat" });
    expect(created.chat_id).toBe(sampleSummary.chat_id);

    const detail = await getChat(sampleSummary.chat_id);
    expect(detail.messages).toEqual([]);

    const renamed = await renameChat(sampleSummary.chat_id, { title: "Renamed Chat" });
    expect(renamed.title).toBe("Renamed Chat");

    await deleteChat(sampleSummary.chat_id);
    expect(fetchSpy).toHaveBeenCalledTimes(5);
    expect(fetchSpy.mock.calls[3]?.[1]?.method).toBe("PATCH");
    expect(fetchSpy.mock.calls[4]?.[1]?.method).toBe("DELETE");
  });
});

describe("streamRagQuery", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("dispatches ordered sources, token, and done SSE events", async () => {
    const sseBody = streamFromChunks([
      'event: sources\ndata: {"event":"sources","query_id":"q-1","sources":[{"document_id":"d-1","filename":"msa.pdf","page_number":2,"section":"Terms","excerpt":"30 days notice.","score":0.94,"chunk_index":0}]}\n\n',
      'event: token\ndata: {"event":"token","delta":"Notice is ","index":0}\n\n',
      'event: token\ndata: {"event":"token","delta":"30 days [1].","index":1}\n\n',
      'event: done\ndata: {"event":"done","query_id":"q-1","finish_reason":"stop","model":"qwen2.5:3b","usage":{"prompt_tokens":50,"completion_tokens":8,"total_tokens":58,"latency_ms":420}}\n\n',
    ]);

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(sseBody, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      })
    );

    const sources = vi.fn();
    const tokens: string[] = [];
    const done = vi.fn();
    const err = vi.fn();

    await streamRagQuery(
      { query: "Notice period?", collection_id: "legal", top_k: 6, history: [] },
      {
        onSources: sources,
        onToken: (e) => tokens.push(e.delta),
        onDone: done,
        onError: err,
      }
    );

    expect(sources).toHaveBeenCalledTimes(1);
    expect(tokens.join("")).toBe("Notice is 30 days [1].");
    expect(done).toHaveBeenCalledWith(
      expect.objectContaining({ finish_reason: "stop", model: "qwen2.5:3b" })
    );
    expect(err).not.toHaveBeenCalled();
  });

  it("throws ApiError on pre-stream 503 failure and handles mid-stream error events", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ code: "VECTOR_STORE_UNAVAILABLE", message: "Qdrant unreachable" }),
        { status: 503, headers: { "Content-Type": "application/json" } }
      )
    );

    await expect(
      streamRagQuery(
        { query: "Hi", collection_id: "default", top_k: 6, history: [] },
        { onSources: vi.fn(), onToken: vi.fn(), onDone: vi.fn(), onError: vi.fn() }
      )
    ).rejects.toBeInstanceOf(ApiError);

    const midErrStream = streamFromChunks([
      'event: sources\ndata: {"event":"sources","query_id":"q-2","sources":[]}\n\n',
      'event: error\ndata: {"event":"error","error":{"code":"MODEL_UNAVAILABLE","message":"Ollama crashed"}}\n\n',
    ]);
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(midErrStream, { status: 200, headers: { "Content-Type": "text/event-stream" } })
    );

    const onError = vi.fn();
    await streamRagQuery(
      { query: "Hi", collection_id: "default", top_k: 6, history: [] },
      { onSources: vi.fn(), onToken: vi.fn(), onDone: vi.fn(), onError }
    );
    expect(onError).toHaveBeenCalledWith(
      expect.objectContaining({
        error: expect.objectContaining({ code: "MODEL_UNAVAILABLE" }),
      })
    );
  });
});

describe("subscribePipelineEvents", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("reconnects with Last-Event-ID header after stream closes", async () => {
    const received: PipelineEvent[] = [];
    const seenLastIds: Array<string | undefined> = [];

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      seenLastIds.push(headers["Last-Event-ID"]);
      if (seenLastIds.length === 1) {
        return new Response(
          streamFromChunks([
            'id: 100-0\nevent: document.status_changed\ndata: {"event":"document.status_changed","event_id":"100-0","timestamp":"2026-12-08T18:00:00Z","document_id":"doc-1","collection_id":"legal","previous_status":"queued","status":"parsing"}\n\n',
          ]),
          { status: 200, headers: { "Content-Type": "text/event-stream" } }
        );
      }
      return new Response(
        streamFromChunks([
          'id: 101-0\nevent: document.status_changed\ndata: {"event":"document.status_changed","event_id":"101-0","timestamp":"2026-12-08T18:00:05Z","document_id":"doc-1","collection_id":"legal","previous_status":"parsing","status":"ready"}\n\n',
        ]),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      );
    });

    const stop = subscribePipelineEvents({
      collectionId: "legal",
      onEvent: (ev) => {
        received.push(ev);
        if (received.length >= 2) {
          stop();
        }
      },
      initialBackoffMs: 10,
      maxBackoffMs: 20,
    });

    await vi.waitFor(() => expect(received).toHaveLength(2));
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(seenLastIds).toEqual([undefined, "100-0"]);
  });
});
