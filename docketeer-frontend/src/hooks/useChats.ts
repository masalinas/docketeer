import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { createChat, deleteChat, getChat, listChats, renameChat } from "../api/client";

export const chatsQueryKey = (collectionId: string) => ["chats", collectionId] as const;
export const chatDetailQueryKey = (chatId: string) => ["chat", chatId] as const;

export function useChats(collectionId: string) {
  return useQuery({
    queryKey: chatsQueryKey(collectionId),
    queryFn: () => listChats(collectionId),
    staleTime: 5_000,
  });
}

export function useChatDetail(chatId: string | null) {
  return useQuery({
    queryKey: chatId ? chatDetailQueryKey(chatId) : ["chat", null],
    queryFn: () => getChat(chatId!),
    enabled: Boolean(chatId),
    staleTime: 5_000,
  });
}

export function useCreateChat(collectionId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { title?: string | null } = {}) =>
      createChat({ collection_id: collectionId, title: payload.title ?? null }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: chatsQueryKey(collectionId) });
    },
  });
}

export function useRenameChat(collectionId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ chatId, title }: { chatId: string; title: string }) =>
      renameChat(chatId, { title }),
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: chatsQueryKey(collectionId) });
      void queryClient.invalidateQueries({ queryKey: chatDetailQueryKey(updated.chat_id) });
    },
  });
}

export function useDeleteChat(collectionId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (chatId: string) => deleteChat(chatId),
    onSuccess: (_data, deletedChatId) => {
      void queryClient.invalidateQueries({ queryKey: chatsQueryKey(collectionId) });
      queryClient.removeQueries({ queryKey: chatDetailQueryKey(deletedChatId) });
    },
  });
}
