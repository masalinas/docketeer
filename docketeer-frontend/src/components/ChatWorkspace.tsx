import {
  AlertCircle,
  Bot,
  FileText,
  Send,
  Sparkles,
  Square,
  SquarePen,
  User,
  X,
} from "lucide-react";
import { type FormEvent, type KeyboardEvent, useRef, useState } from "react";

import { ApiError } from "../api/client";
import { streamRagQuery } from "../api/queryStream";
import {
  type ApiErrorEnvelope,
  type DocumentListItem,
  MAX_HISTORY_TURNS,
  type QueryHistoryMessage,
  type QueryUsage,
  type SourceCitation,
} from "../api/types";
import { CitationList } from "./CitationList";

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: SourceCitation[];
  model?: string;
  usage?: QueryUsage;
  error?: ApiErrorEnvelope;
  isStreaming?: boolean;
}

interface ChatWorkspaceProps {
  collectionId: string;
  chatId?: string | null;
  messages: ChatMessageItem[];
  isLoadingThread?: boolean;
  selectedDocuments: DocumentListItem[];
  onEnsureChat?: () => Promise<string>;
  onMessagesChange: (updater: (prev: ChatMessageItem[]) => ChatMessageItem[]) => void;
  onStreamingChange?: (streaming: boolean) => void;
  onTurnComplete?: (completedChatId: string | null) => void;
  onNewChat?: () => void;
  onRemoveScopedDocument: (documentId: string) => void;
  onClearScope: () => void;
}

function renderAnswerWithCitations(
  text: string,
  sourceCount: number,
  onClickCitation: (zeroBasedIndex: number) => void
) {
  if (!text) {
    return null;
  }
  const parts = text.split(/(\[\d+\])/g);
  return parts.map((part, idx) => {
    const match = /^\[(\d+)\]$/.exec(part);
    if (match) {
      const citationNum = Number(match[1]);
      if (citationNum >= 1 && citationNum <= sourceCount) {
        return (
          <button
            key={`cit-${idx}`}
            type="button"
            onClick={() => onClickCitation(citationNum - 1)}
            className="mx-0.5 inline-flex items-center rounded bg-indigo-100 px-1 py-0.5 font-mono text-[11px] font-semibold text-indigo-700 hover:bg-indigo-200"
          >
            {part}
          </button>
        );
      }
    }
    return <span key={`txt-${idx}`}>{part}</span>;
  });
}

export function ChatWorkspace({
  collectionId,
  chatId = null,
  messages,
  isLoadingThread = false,
  selectedDocuments,
  onEnsureChat,
  onMessagesChange,
  onStreamingChange,
  onTurnComplete,
  onNewChat,
  onRemoveScopedDocument,
  onClearScope,
}: ChatWorkspaceProps) {
  const [input, setInput] = useState("");
  const [topK, setTopK] = useState(6);
  const [isStreaming, setIsStreaming] = useState(false);
  const [activeCitationByMsg, setActiveCitationByMsg] = useState<Record<string, number | null>>(
    {}
  );
  const abortRef = useRef<AbortController | null>(null);

  const setStreamingState = (streaming: boolean) => {
    setIsStreaming(streaming);
    onStreamingChange?.(streaming);
  };

  const handleStop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreamingState(false);
    onMessagesChange((prev) =>
      prev.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m))
    );
  };

  const submitQuestion = async () => {
    const trimmed = input.trim();
    if (!trimmed || isStreaming) {
      return;
    }

    const history: QueryHistoryMessage[] = messages
      .filter((m) => m.content.trim().length > 0 && !m.isStreaming)
      .slice(-MAX_HISTORY_TURNS)
      .map((m) => ({ role: m.role, content: m.content }));

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now() + 1}`;

    setInput("");
    setStreamingState(true);

    onMessagesChange((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: trimmed, sources: [] },
      {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        sources: [],
        isStreaming: true,
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    const patchAssistant = (patch: (msg: ChatMessageItem) => ChatMessageItem) => {
      onMessagesChange((prev) =>
        prev.map((m) => (m.id === assistantMsgId ? patch(m) : m))
      );
    };

    let resolvedChatId: string | null = chatId;

    try {
      if (!resolvedChatId && onEnsureChat) {
        resolvedChatId = await onEnsureChat();
      }

      await streamRagQuery(
        {
          query: trimmed,
          collection_id: collectionId,
          chat_id: resolvedChatId,
          document_ids:
            selectedDocuments.length > 0
              ? selectedDocuments.map((d) => d.document_id)
              : null,
          top_k: topK,
          history,
        },
        {
          signal: controller.signal,
          onSources: (ev) => {
            patchAssistant((m) => ({ ...m, sources: ev.sources }));
          },
          onToken: (ev) => {
            patchAssistant((m) => ({ ...m, content: m.content + ev.delta }));
          },
          onDone: (ev) => {
            patchAssistant((m) => ({
              ...m,
              model: ev.model,
              usage: ev.usage,
              isStreaming: false,
            }));
          },
          onError: (ev) => {
            patchAssistant((m) => ({
              ...m,
              error: ev.error,
              isStreaming: false,
            }));
          },
        }
      );
    } catch (err) {
      if (controller.signal.aborted) {
        patchAssistant((m) => ({ ...m, isStreaming: false }));
      } else if (err instanceof ApiError) {
        patchAssistant((m) => ({
          ...m,
          error: { code: err.code, message: err.message, details: err.details },
          isStreaming: false,
        }));
      } else {
        patchAssistant((m) => ({
          ...m,
          error: {
            code: "INTERNAL_ERROR",
            message: err instanceof Error ? err.message : "Query failed unexpectedly.",
          },
          isStreaming: false,
        }));
      }
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      setStreamingState(false);
      patchAssistant((m) => (m.isStreaming ? { ...m, isStreaming: false } : m));
      onTurnComplete?.(resolvedChatId);
    }
  };

  const handleFormSubmit = (ev: FormEvent) => {
    ev.preventDefault();
    void submitQuestion();
  };

  const handleKeyDown = (ev: KeyboardEvent<HTMLTextAreaElement>) => {
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      void submitQuestion();
    }
  };

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Scope & controls bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-6 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium text-slate-500">Scope:</span>
          <span className="rounded-full bg-slate-900 px-2.5 py-0.5 font-mono text-[11px] font-medium text-white">
            {collectionId}
          </span>
          {selectedDocuments.length === 0 ? (
            <span className="text-slate-500">All ready documents</span>
          ) : (
            <>
              {selectedDocuments.map((doc) => (
                <span
                  key={doc.document_id}
                  className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-800"
                >
                  <FileText className="h-3 w-3" />
                  <span className="max-w-[140px] truncate">{doc.filename}</span>
                  <button
                    type="button"
                    onClick={() => onRemoveScopedDocument(doc.document_id)}
                    aria-label={`Remove ${doc.filename} from scope`}
                    className="rounded-full hover:bg-indigo-200/70"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              <button
                type="button"
                onClick={onClearScope}
                className="text-[11px] font-medium text-slate-500 hover:text-slate-700"
              >
                Clear scope
              </button>
            </>
          )}
        </div>

        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-slate-600">
            <span>Top-K:</span>
            <select
              value={topK}
              onChange={(e) => setTopK(Number(e.target.value))}
              aria-label="Top-K chunks"
              className="rounded-md border border-slate-300 bg-white px-2 py-0.5 text-xs font-medium text-slate-800"
            >
              {[3, 6, 10, 15].map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
          </label>

          {messages.length > 0 && !isStreaming && (
            <button
              type="button"
              onClick={() => {
                if (onNewChat) {
                  onNewChat();
                } else {
                  onMessagesChange(() => []);
                }
              }}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            >
              <SquarePen className="h-3.5 w-3.5" />
              New chat
            </button>
          )}
        </div>
      </div>

      {/* Messages area */}
      <div className="flex-1 overflow-y-auto px-6 py-6">
        {isLoadingThread && messages.length === 0 ? (
          <div className="mx-auto flex max-w-xl flex-col items-center justify-center py-16 text-center">
            <p className="text-sm text-slate-500">Loading conversation...</p>
          </div>
        ) : messages.length === 0 ? (
          <div className="mx-auto flex max-w-xl flex-col items-center justify-center py-16 text-center">
            <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
              <Sparkles className="h-6 w-6" />
            </div>
            <h2 className="text-lg font-semibold text-slate-900">
              Ask questions grounded in your private documents
            </h2>
            <p className="mt-2 text-sm text-slate-500">
              Answers stream live using hybrid dense + BM25 search with verifiable page and section
              citations. Switch to <strong>Documents</strong> to upload files or narrow the scope.
            </p>
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-5">
            {messages.map((msg) => {
              if (msg.role === "user") {
                return (
                  <div key={msg.id} className="flex justify-end">
                    <div className="flex max-w-[80%] items-start gap-2.5 rounded-2xl bg-slate-900 px-4 py-3 text-sm text-white shadow-xs">
                      <User className="mt-0.5 h-4 w-4 shrink-0 text-slate-300" />
                      <p className="whitespace-pre-wrap">{msg.content}</p>
                    </div>
                  </div>
                );
              }

              const activeCitation = activeCitationByMsg[msg.id] ?? null;

              return (
                <div
                  key={msg.id}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs"
                >
                  <div className="mb-2 flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700">
                      <Bot className="h-4 w-4" />
                      Docketeer
                    </span>
                    {msg.model && msg.usage && (
                      <span className="font-mono text-[11px] text-slate-400">
                        {msg.model} · {msg.usage.latency_ms} ms
                        {msg.usage.total_tokens !== null ? ` · ${msg.usage.total_tokens} tok` : ""}
                      </span>
                    )}
                  </div>

                  <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
                    {renderAnswerWithCitations(msg.content, msg.sources.length, (idx) =>
                      setActiveCitationByMsg((prev) => ({
                        ...prev,
                        [msg.id]: prev[msg.id] === idx ? null : idx,
                      }))
                    )}
                    {msg.isStreaming && (
                      <span
                        aria-label="Streaming response"
                        className="ml-1 inline-block h-4 w-1.5 animate-pulse bg-indigo-500 align-middle"
                      />
                    )}
                  </div>

                  {msg.error && (
                    <div
                      role="alert"
                      className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800"
                    >
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                      <div>
                        <span className="font-mono font-semibold">{msg.error.code}</span>:{" "}
                        {msg.error.message}
                      </div>
                    </div>
                  )}

                  <CitationList
                    sources={msg.sources}
                    activeIndex={activeCitation}
                    onSelectIndex={(idx) =>
                      setActiveCitationByMsg((prev) => ({ ...prev, [msg.id]: idx }))
                    }
                  />
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Composer */}
      <form
        onSubmit={handleFormSubmit}
        className="border-t border-slate-200 bg-white px-6 py-4"
      >
        <div className="mx-auto flex max-w-3xl items-end gap-2">
          <textarea
            rows={2}
            value={input}
            disabled={isStreaming}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={`Ask a question about "${collectionId}"... (Enter to send, Shift+Enter for newline)`}
            aria-label="Ask a question"
            className="flex-1 resize-none rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 disabled:bg-slate-50"
          />

          {isStreaming ? (
            <button
              type="button"
              onClick={handleStop}
              className="inline-flex h-11 items-center gap-1.5 rounded-xl bg-rose-600 px-4 text-xs font-semibold text-white hover:bg-rose-700"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex h-11 items-center gap-1.5 rounded-xl bg-indigo-600 px-4 text-xs font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              Send
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
