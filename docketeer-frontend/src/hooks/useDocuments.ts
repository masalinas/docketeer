import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { deleteDocument, listDocuments, uploadDocuments } from "../api/client";
import type { DocumentStatus } from "../api/types";
import { collectionsQueryKey } from "./useCollections";

export interface DocumentFilters {
  collectionId: string;
  status: DocumentStatus | "";
  q: string;
}

export function documentsQueryKey(filters: DocumentFilters) {
  return ["documents", filters.collectionId, filters.status, filters.q] as const;
}

export function useDocumentsInfinite(filters: DocumentFilters) {
  return useInfiniteQuery({
    queryKey: documentsQueryKey(filters),
    queryFn: ({ pageParam }) =>
      listDocuments({
        collectionId: filters.collectionId,
        status: filters.status,
        q: filters.q,
        cursor: pageParam,
        limit: 20,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.next_cursor : undefined),
  });
}

export function useUploadDocuments(collectionId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (files: File[]) => uploadDocuments(collectionId, files),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents", collectionId] });
      void queryClient.invalidateQueries({ queryKey: collectionsQueryKey });
    },
  });
}

export function useDeleteDocument(collectionId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) => deleteDocument(documentId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents", collectionId] });
      void queryClient.invalidateQueries({ queryKey: collectionsQueryKey });
    },
  });
}
