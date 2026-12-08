import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { createCollection, listCollections } from "../api/client";
import type { CollectionCreateRequest } from "../api/types";

export const collectionsQueryKey = ["collections"] as const;

export function useCollections() {
  return useQuery({
    queryKey: collectionsQueryKey,
    queryFn: listCollections,
    staleTime: 10_000,
  });
}

export function useCreateCollection() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CollectionCreateRequest) => createCollection(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: collectionsQueryKey });
    },
  });
}
