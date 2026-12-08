import { AlertTriangle, FileText, Loader2, Search, Trash2 } from "lucide-react";
import { useState } from "react";

import {
  type ApiErrorEnvelope,
  DOCUMENT_STATUS_VALUES,
  type DocumentListItem,
  type DocumentStatus,
} from "../api/types";
import type { LiveDocumentProgress } from "../hooks/usePipelineEvents";

interface DocumentTableProps {
  documents: DocumentListItem[];
  isLoading: boolean;
  isFetchingNextPage: boolean;
  hasNextPage: boolean;
  searchQuery: string;
  statusFilter: DocumentStatus | "";
  selectedDocumentIds: string[];
  progressByDocId: Record<string, LiveDocumentProgress>;
  errorByDocId: Record<string, ApiErrorEnvelope>;
  deletingDocumentId: string | null;
  onSearchChange: (q: string) => void;
  onStatusFilterChange: (status: DocumentStatus | "") => void;
  onToggleSelectDocument: (documentId: string) => void;
  onLoadMore: () => void;
  onDeleteDocument: (documentId: string) => void;
}

const STATUS_BADGE_STYLES: Record<DocumentStatus, string> = {
  queued: "bg-slate-100 text-slate-700",
  parsing: "bg-sky-100 text-sky-800",
  chunking: "bg-cyan-100 text-cyan-800",
  embedding: "bg-indigo-100 text-indigo-800",
  indexing: "bg-violet-100 text-violet-800",
  ready: "bg-emerald-100 text-emerald-800",
  failed: "bg-rose-100 text-rose-800",
};

function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function DocumentTable({
  documents,
  isLoading,
  isFetchingNextPage,
  hasNextPage,
  searchQuery,
  statusFilter,
  selectedDocumentIds,
  progressByDocId,
  errorByDocId,
  deletingDocumentId,
  onSearchChange,
  onStatusFilterChange,
  onToggleSelectDocument,
  onLoadMore,
  onDeleteDocument,
}: DocumentTableProps) {
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null);
  const selectedSet = new Set(selectedDocumentIds);

  return (
    <div className="rounded-2xl border border-slate-200 bg-white shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search documents by filename..."
            aria-label="Search documents"
            className="w-full rounded-lg border border-slate-300 py-1.5 pr-3 pl-9 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
          />
        </div>

        <select
          value={statusFilter}
          onChange={(e) => onStatusFilterChange(e.target.value as DocumentStatus | "")}
          aria-label="Filter by status"
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
        >
          <option value="">All statuses</option>
          {DOCUMENT_STATUS_VALUES.map((st) => (
            <option key={st} value={st}>
              {st}
            </option>
          ))}
        </select>
      </div>

      {isLoading ? (
        <div className="flex items-center justify-center gap-2 py-14 text-xs text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading documents...
        </div>
      ) : documents.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-14 text-center">
          <FileText className="mb-2 h-8 w-8 text-slate-300" />
          <p className="text-sm font-medium text-slate-700">No documents found</p>
          <p className="mt-1 text-xs text-slate-500">
            Upload files above or adjust your search and status filters.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <th className="w-10 px-4 py-2.5">Scope</th>
                <th className="px-4 py-2.5">Document</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Pages / Chunks</th>
                <th className="px-4 py-2.5">Size</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {documents.map((doc) => {
                const liveProgress = progressByDocId[doc.document_id];
                const liveError = errorByDocId[doc.document_id];
                const isSelected = selectedSet.has(doc.document_id);
                const isDeleting = deletingDocumentId === doc.document_id;
                const isConfirming = confirmingDeleteId === doc.document_id;
                const isInProgress =
                  doc.status !== "ready" && doc.status !== "failed";

                return (
                  <tr key={doc.document_id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={() => onToggleSelectDocument(doc.document_id)}
                        aria-label={`Select ${doc.filename} for chat`}
                        className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-900">{doc.filename}</div>
                      <div className="font-mono text-[10px] text-slate-400">
                        {doc.document_id.slice(0, 8)}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-col gap-1">
                        <span
                          className={`inline-flex w-fit items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${STATUS_BADGE_STYLES[doc.status]}`}
                        >
                          {isInProgress && <Loader2 className="h-3 w-3 animate-spin" />}
                          {doc.status}
                        </span>
                        {liveProgress && isInProgress && (
                          <div className="w-36">
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                              <div
                                className="h-full rounded-full bg-indigo-600 transition-all"
                                style={{ width: `${Math.min(100, Math.max(0, liveProgress.percent))}%` }}
                              />
                            </div>
                            <span className="text-[10px] text-slate-500">
                              {liveProgress.percent.toFixed(0)}% ({liveProgress.processedUnits}/
                              {liveProgress.totalUnits})
                            </span>
                          </div>
                        )}
                        {doc.status === "failed" && liveError && (
                          <span className="inline-flex items-center gap-1 text-[11px] text-rose-700">
                            <AlertTriangle className="h-3 w-3 shrink-0" />
                            {liveError.code}: {liveError.message}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      {doc.page_count ?? "—"} / {doc.chunk_count ?? "—"}
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      {formatBytes(doc.file_size_bytes)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      {isConfirming ? (
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={isDeleting}
                            onClick={() => {
                              setConfirmingDeleteId(null);
                              onDeleteDocument(doc.document_id);
                            }}
                            className="rounded-md bg-rose-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                          >
                            Confirm delete
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmingDeleteId(null)}
                            className="rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          disabled={isDeleting}
                          onClick={() => setConfirmingDeleteId(doc.document_id)}
                          aria-label={`Delete ${doc.filename}`}
                          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-500 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Delete
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {hasNextPage && (
        <div className="flex justify-center border-t border-slate-100 p-3">
          <button
            type="button"
            disabled={isFetchingNextPage}
            onClick={onLoadMore}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {isFetchingNextPage && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {isFetchingNextPage ? "Loading..." : "Load more"}
          </button>
        </div>
      )}
    </div>
  );
}
