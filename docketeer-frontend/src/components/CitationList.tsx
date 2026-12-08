import { BookMarked, ChevronDown, FileText } from "lucide-react";

import type { SourceCitation } from "../api/types";

interface CitationListProps {
  sources: SourceCitation[];
  activeIndex: number | null;
  onSelectIndex: (index: number | null) => void;
}

export function CitationList({ sources, activeIndex, onSelectIndex }: CitationListProps) {
  if (sources.length === 0) {
    return null;
  }

  return (
    <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
          <BookMarked className="h-3.5 w-3.5" />
          Sources ({sources.length})
        </span>
        {sources.map((src, idx) => {
          const isActive = activeIndex === idx;
          return (
            <button
              key={`${src.document_id}-${src.chunk_index}-${idx}`}
              type="button"
              onClick={() => onSelectIndex(isActive ? null : idx)}
              aria-expanded={isActive}
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                isActive
                  ? "border-indigo-500 bg-indigo-600 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:border-indigo-300 hover:bg-indigo-50"
              }`}
            >
              <span className="font-mono font-semibold">[{idx + 1}]</span>
              <span className="max-w-[140px] truncate">{src.filename}</span>
              {src.page_number !== null && (
                <span className="opacity-75">p.{src.page_number}</span>
              )}
            </button>
          );
        })}
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        {sources.map((src, idx) => {
          const isExpanded = activeIndex === idx;
          return (
            <div
              key={`card-${src.document_id}-${src.chunk_index}-${idx}`}
              className={`rounded-xl border p-3 transition-colors ${
                isExpanded
                  ? "border-indigo-400 bg-indigo-50/40 ring-1 ring-indigo-300 sm:col-span-2"
                  : "border-slate-200 bg-slate-50/70 hover:border-slate-300"
              }`}
            >
              <button
                type="button"
                onClick={() => onSelectIndex(isExpanded ? null : idx)}
                className="flex w-full items-start justify-between gap-2 text-left"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                    <span className="rounded bg-indigo-100 px-1.5 py-0.5 font-mono text-[10px] text-indigo-700">
                      [{idx + 1}]
                    </span>
                    <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <span className="truncate">{src.filename}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                    {src.page_number !== null && <span>Page {src.page_number}</span>}
                    {src.section && <span className="truncate">· {src.section}</span>}
                    <span>· Chunk #{src.chunk_index}</span>
                    <span>· Score {src.score.toFixed(3)}</span>
                  </div>
                </div>
                <ChevronDown
                  className={`mt-0.5 h-4 w-4 shrink-0 text-slate-400 transition-transform ${
                    isExpanded ? "rotate-180 text-indigo-600" : ""
                  }`}
                />
              </button>

              <p
                className={`mt-2 text-xs leading-relaxed text-slate-700 ${
                  isExpanded ? "whitespace-pre-wrap" : "line-clamp-2"
                }`}
              >
                {src.excerpt}
              </p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
