import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { type ChatMessageItem, ChatWorkspace } from "./ChatWorkspace";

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

function Harness({ collectionId = "legal" }: { collectionId?: string }) {
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  return (
    <ChatWorkspace
      collectionId={collectionId}
      messages={messages}
      selectedDocuments={[]}
      onMessagesChange={setMessages}
      onRemoveScopedDocument={vi.fn()}
      onClearScope={vi.fn()}
    />
  );
}

describe("ChatWorkspace", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("streams sources, incremental tokens, done telemetry, and expands citation inspection", async () => {
    const user = userEvent.setup();
    const sse = streamFromChunks([
      'event: sources\ndata: {"event":"sources","query_id":"q-1","sources":[{"document_id":"d-1","filename":"msa.pdf","page_number":14,"section":"Section 9.3","excerpt":"Breaches must be reported within 48 hours of confirmation.","score":0.942,"chunk_index":53}]}\n\n',
      'event: token\ndata: {"event":"token","delta":"Confirmed breaches must be reported within ","index":0}\n\n',
      'event: token\ndata: {"event":"token","delta":"48 hours [1].","index":1}\n\n',
      'event: done\ndata: {"event":"done","query_id":"q-1","finish_reason":"stop","model":"qwen2.5:3b","usage":{"prompt_tokens":100,"completion_tokens":12,"total_tokens":112,"latency_ms":350}}\n\n',
    ]);

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } })
    );

    render(<Harness />);

    await user.type(screen.getByLabelText(/Ask a question/i), "What is the breach timeline?");
    await user.click(screen.getByRole("button", { name: /Send/i }));

    expect(await screen.findByText(/Confirmed breaches must be reported within/i)).toBeInTheDocument();
    expect(screen.getByText(/qwen2\.5:3b · 350 ms · 112 tok/i)).toBeInTheDocument();
    expect(screen.getByText(/Section 9\.3/)).toBeInTheDocument();
    expect(screen.getByText(/Chunk #53/)).toBeInTheDocument();

    // Click inline [1] citation chip to expand source card
    const citationButtons = screen.getAllByRole("button", { name: /\[1\]/ });
    await user.click(citationButtons[0]!);
    expect(
      screen.getByText("Breaches must be reported within 48 hours of confirmation.")
    ).toBeInTheDocument();
  });

  it("aborts an active stream when clicking Stop while preserving already received tokens", async () => {
    const user = userEvent.setup();
    const encoder = new TextEncoder();

    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null;
    const controlledStream = new ReadableStream<Uint8Array>({
      start(controller) {
        streamController = controller;
        controller.enqueue(
          encoder.encode(
            'event: sources\ndata: {"event":"sources","query_id":"q-2","sources":[]}\n\n' +
              'event: token\ndata: {"event":"token","delta":"Partial answer ","index":0}\n\n'
          )
        );
      },
      cancel() {
        streamController = null;
      },
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(controlledStream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      })
    );

    render(<Harness />);

    await user.type(screen.getByLabelText(/Ask a question/i), "Long question");
    await user.click(screen.getByRole("button", { name: /Send/i }));

    expect(await screen.findByText(/Partial answer/)).toBeInTheDocument();
    const stopBtn = screen.getByRole("button", { name: /Stop/i });
    await user.click(stopBtn);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Send/i })).toBeInTheDocument()
    );
    expect(screen.getByText(/Partial answer/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Ask a question/i)).not.toBeDisabled();
    if (streamController) {
      try {
        (streamController as ReadableStreamDefaultController<Uint8Array>).close();
      } catch {
        // Already canceled by abort
      }
    }
  });

  it("retains partial tokens on mid-stream error SSE event and renders contract error banner", async () => {
    const user = userEvent.setup();
    const midErr = streamFromChunks([
      'event: sources\ndata: {"event":"sources","query_id":"q-3","sources":[]}\n\n',
      'event: token\ndata: {"event":"token","delta":"Starting answer... ","index":0}\n\n',
      'event: error\ndata: {"event":"error","error":{"code":"MODEL_UNAVAILABLE","message":"Ollama timed out mid-generation"}}\n\n',
    ]);

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(midErr, { status: 200, headers: { "Content-Type": "text/event-stream" } })
    );

    render(<Harness />);

    await user.type(screen.getByLabelText(/Ask a question/i), "Trigger mid-stream error");
    await user.click(screen.getByRole("button", { name: /Send/i }));

    expect(await screen.findByText(/Starting answer\.\.\./)).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "MODEL_UNAVAILABLE: Ollama timed out mid-generation"
    );
  });

  it("lazily creates a persisted chat on first submit, forwards chat_id, and notifies onTurnComplete", async () => {
    const user = userEvent.setup();
    const sse = streamFromChunks([
      'event: sources\ndata: {"event":"sources","query_id":"q-4","sources":[]}\n\n',
      'event: token\ndata: {"event":"token","delta":"Saved answer.","index":0}\n\n',
      'event: done\ndata: {"event":"done","query_id":"q-4","finish_reason":"stop","model":"qwen2.5:3b","usage":{"prompt_tokens":10,"completion_tokens":3,"total_tokens":13,"latency_ms":90}}\n\n',
    ]);

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } })
    );
    const onEnsureChat = vi.fn().mockResolvedValue("chat-uuid-123");
    const onTurnComplete = vi.fn();
    const onNewChat = vi.fn();

    function PersistentHarness() {
      const [messages, setMessages] = useState<ChatMessageItem[]>([]);
      return (
        <ChatWorkspace
          collectionId="default"
          chatId={null}
          messages={messages}
          selectedDocuments={[]}
          onEnsureChat={onEnsureChat}
          onMessagesChange={setMessages}
          onTurnComplete={onTurnComplete}
          onNewChat={onNewChat}
          onRemoveScopedDocument={vi.fn()}
          onClearScope={vi.fn()}
        />
      );
    }

    render(<PersistentHarness />);

    await user.type(screen.getByLabelText(/Ask a question/i), "First persisted question");
    await user.click(screen.getByRole("button", { name: /Send/i }));

    expect(await screen.findByText(/Saved answer\./)).toBeInTheDocument();
    expect(onEnsureChat).toHaveBeenCalledTimes(1);
    expect(onTurnComplete).toHaveBeenCalledWith("chat-uuid-123");

    const [, init] = fetchSpy.mock.calls[0]!;
    const sentBody = JSON.parse(String(init?.body)) as { chat_id?: string | null };
    expect(sentBody.chat_id).toBe("chat-uuid-123");

    await user.click(screen.getByRole("button", { name: /New chat/i }));
    expect(onNewChat).toHaveBeenCalledTimes(1);
  });
});
