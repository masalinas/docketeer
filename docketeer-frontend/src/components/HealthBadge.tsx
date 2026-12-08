import { Activity, AlertTriangle, CheckCircle2, ChevronDown, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { DependencyHealthStatus, HealthResponse, OverallHealthStatus } from "../api/types";

interface HealthBadgeProps {
  health: HealthResponse | undefined;
  isLoading: boolean;
  isError: boolean;
}

const OVERALL_STYLES: Record<
  OverallHealthStatus,
  { badge: string; label: string; dot: string }
> = {
  ok: {
    badge: "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100",
    label: "System Healthy",
    dot: "bg-emerald-500",
  },
  degraded: {
    badge: "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100",
    label: "System Degraded",
    dot: "bg-amber-500",
  },
  unhealthy: {
    badge: "border-rose-200 bg-rose-50 text-rose-800 hover:bg-rose-100",
    label: "System Unhealthy",
    dot: "bg-rose-500",
  },
};

const DEP_BADGE_STYLES: Record<DependencyHealthStatus, string> = {
  ok: "bg-emerald-100 text-emerald-800",
  degraded: "bg-amber-100 text-amber-800",
  unavailable: "bg-rose-100 text-rose-800",
  disabled: "bg-slate-100 text-slate-600",
};

const DEPENDENCY_ORDER: Array<keyof HealthResponse["dependencies"]> = [
  "postgres",
  "redis",
  "s3",
  "qdrant",
  "embeddings",
  "llm",
  "reranker",
];

export function HealthBadge({ health, isLoading, isError }: HealthBadgeProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const onPointerDown = (ev: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(ev.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => document.removeEventListener("mousedown", onPointerDown);
  }, [open]);

  if (isLoading && !health) {
    return (
      <div className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-500">
        <Activity className="h-3.5 w-3.5 animate-pulse" />
        Checking health...
      </div>
    );
  }

  const effectiveStatus: OverallHealthStatus = health
    ? health.status
    : isError
      ? "unhealthy"
      : "degraded";
  const style = OVERALL_STYLES[effectiveStatus];

  const Icon =
    effectiveStatus === "ok"
      ? CheckCircle2
      : effectiveStatus === "degraded"
        ? AlertTriangle
        : XCircle;

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        aria-label="System health diagnostics"
        className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${style.badge}`}
      >
        <span className={`h-2 w-2 rounded-full ${style.dot}`} />
        <Icon className="h-3.5 w-3.5" />
        <span>{style.label}</span>
        <ChevronDown className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Dependency health details"
          className="absolute right-0 z-30 mt-2 w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-lg"
        >
          <div className="mb-3 flex items-center justify-between border-b border-slate-100 pb-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Service Dependencies</h3>
              <p className="text-xs text-slate-500">
                {health ? `API v${health.version}` : "Backend unreachable"}
              </p>
            </div>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase ${
                effectiveStatus === "ok"
                  ? "bg-emerald-100 text-emerald-800"
                  : effectiveStatus === "degraded"
                    ? "bg-amber-100 text-amber-800"
                    : "bg-rose-100 text-rose-800"
              }`}
            >
              {effectiveStatus}
            </span>
          </div>

          {health ? (
            <ul className="space-y-2">
              {DEPENDENCY_ORDER.map((depKey) => {
                const dep = health.dependencies[depKey];
                return (
                  <li
                    key={depKey}
                    className="rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
                        {depKey}
                      </span>
                      <div className="flex items-center gap-2">
                        {dep.latency_ms !== null && dep.latency_ms !== undefined && (
                          <span className="text-[11px] text-slate-500">
                            {dep.latency_ms.toFixed(1)} ms
                          </span>
                        )}
                        <span
                          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${DEP_BADGE_STYLES[dep.status]}`}
                        >
                          {dep.status}
                        </span>
                      </div>
                    </div>
                    {dep.message && (
                      <p className="mt-1 text-[11px] text-slate-600">{dep.message}</p>
                    )}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-xs text-rose-700">
              Unable to reach <code>/api/v1/health</code>. Verify that the Docketeer backend is
              running.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
