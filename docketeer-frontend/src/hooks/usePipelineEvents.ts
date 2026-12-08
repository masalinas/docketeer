import { type InfiniteData, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  type PipelineConnectionState,
  subscribePipelineEvents,
} from "../api/events";
import type {
  ApiErrorEnvelope,
  DocumentListResponse,
  DocumentStatus,
  PipelineEvent,
} from "../api/types";
import { collectionsQueryKey } from "./useCollections";

export interface LiveDocumentProgress {
  stage: DocumentStatus;
  percent: number;
  processedUnits: number;
  totalUnits: number;
}

export interface PipelineEventsState {
  connectionState: PipelineConnectionState;
  progressByDocId: Record<string, LiveDocumentProgress>;
  errorByDocId: Record<string, ApiErrorEnvelope>;
}

export function usePipelineEvents(collectionId: string, enabled = true): PipelineEventsState {
  const queryClient = useQueryClient();
  const [connectionState, setConnectionState] = useState<PipelineConnectionState>(
    enabled ? "connecting" : "disconnected"
  );
  const [progressByDocId, setProgressByDocId] = useState<Record<string, LiveDocumentProgress>>({});
  const [errorByDocId, setErrorByDocId] = useState<Record<string, ApiErrorEnvelope>>({});

  useEffect(() => {
    if (!enabled) {
      setConnectionState("disconnected");
      return;
    }

    setProgressByDocId({});
    setErrorByDocId({});

    const handleEvent = (event: PipelineEvent) => {
      if (event.event === "document.progress") {
        setProgressByDocId((prev) => ({
          ...prev,
          [event.document_id]: {
            stage: event.stage,
            percent: event.percent,
            processedUnits: event.processed_units,
            totalUnits: event.total_units,
          },
        }));
        return;
      }

      if (event.event === "document.status_changed") {
        const isTerminal = event.status === "ready" || event.status === "failed";
        if (isTerminal) {
          setProgressByDocId((prev) => {
            if (!(event.document_id in prev)) {
              return prev;
            }
            const next = { ...prev };
            delete next[event.document_id];
            return next;
          });
        }
        if (event.status === "failed" && event.error) {
          const errObj = event.error;
          setErrorByDocId((prev) => ({ ...prev, [event.document_id]: errObj }));
        } else if (event.status === "ready") {
          setErrorByDocId((prev) => {
            if (!(event.document_id in prev)) {
              return prev;
            }
            const next = { ...prev };
            delete next[event.document_id];
            return next;
          });
        }

        // Optimistically patch document status in matching infinite queries
        queryClient.setQueriesData<InfiniteData<DocumentListResponse>>(
          { queryKey: ["documents", collectionId] },
          (oldData) => {
            if (!oldData) {
              return oldData;
            }
            return {
              ...oldData,
              pages: oldData.pages.map((page) => ({
                ...page,
                items: page.items.map((item) =>
                  item.document_id === event.document_id
                    ? { ...item, status: event.status, updated_at: event.timestamp }
                    : item
                ),
              })),
            };
          }
        );

        if (isTerminal) {
          void queryClient.invalidateQueries({ queryKey: ["documents", collectionId] });
          void queryClient.invalidateQueries({ queryKey: collectionsQueryKey });
        }
      }
    };

    const unsubscribe = subscribePipelineEvents({
      collectionId,
      onEvent: handleEvent,
      onConnectionStateChange: setConnectionState,
    });

    return () => {
      unsubscribe();
    };
  }, [collectionId, enabled, queryClient]);

  return { connectionState, progressByDocId, errorByDocId };
}
