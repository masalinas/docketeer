import { Radio } from "lucide-react";

import type { PipelineConnectionState } from "../api/events";
import type { Collection, HealthResponse } from "../api/types";
import { HealthBadge } from "./HealthBadge";

interface HeaderProps {
  activeCollection: Collection | undefined;
  activeCollectionId: string;
  pipelineConnection: PipelineConnectionState;
  health: HealthResponse | undefined;
  isHealthLoading: boolean;
  isHealthError: boolean;
}

const STREAM_LABELS: Record<PipelineConnectionState, { label: string; dot: string }> = {
  connected: { label: "Live events", dot: "bg-emerald-500" },
  connecting: { label: "Connecting...", dot: "bg-amber-400 animate-pulse" },
  reconnecting: { label: "Reconnecting...", dot: "bg-amber-500 animate-pulse" },
  disconnected: { label: "Offline", dot: "bg-slate-300" },
};

export function Header({
  activeCollection,
  activeCollectionId,
  pipelineConnection,
  health,
  isHealthLoading,
  isHealthError,
}: HeaderProps) {
  const streamMeta = STREAM_LABELS[pipelineConnection];

  return (
    <header className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-6">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <h1 className="truncate text-base font-semibold text-slate-900">
            {activeCollection?.name ?? activeCollectionId}
          </h1>
          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
            {activeCollectionId}
          </span>
        </div>
        {activeCollection?.description && (
          <p className="truncate text-xs text-slate-500">{activeCollection.description}</p>
        )}
      </div>

      <div className="flex items-center gap-3">
        <div
          className="hidden items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600 sm:inline-flex"
          title="Real-time SSE ingestion pipeline stream"
        >
          <span className={`h-1.5 w-1.5 rounded-full ${streamMeta.dot}`} />
          <Radio className="h-3 w-3 text-slate-400" />
          <span>{streamMeta.label}</span>
        </div>

        <HealthBadge health={health} isLoading={isHealthLoading} isError={isHealthError} />
      </div>
    </header>
  );
}
