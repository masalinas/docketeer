import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import type { ChatMessage, CollectionCreateRequest, DocumentStatus } from "./api/types";
import { type ChatMessageItem, ChatWorkspace } from "./components/ChatWorkspace";
import { CreateCollectionModal } from "./components/CreateCollectionModal";
import { DocumentTable } from "./components/DocumentTable";
import { DocumentUploadZone } from "./components/DocumentUploadZone";
import { Header } from "./components/Header";
import { Sidebar, type WorkspaceTab } from "./components/Sidebar";
import {
  chatDetailQueryKey,
  chatsQueryKey,
  useChatDetail,
  useChats,
  useCreateChat,
  useDeleteChat,
  useRenameChat,
} from "./hooks/useChats";
import { useCollections, useCreateCollection } from "./hooks/useCollections";
import {
  useDeleteDocument,
  useDocumentsInfinite,
  useUploadDocuments,
} from "./hooks/useDocuments";
import { useHealth } from "./hooks/useHealth";
import { usePipelineEvents } from "./hooks/usePipelineEvents";

function mapPersistedMessage(msg: ChatMessage): ChatMessageItem {
  return {
    id: msg.message_id,
    role: msg.role,
    content: msg.content,
    sources: msg.sources,
    model: msg.model ?? undefined,
    usage: msg.usage ?? undefined,
    error: msg.error ?? undefined,
  };
}

export function App() {
  const queryClient = useQueryClient();
  const [activeCollectionId, setActiveCollectionId] = useState("default");
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("chat");
  const [createModalOpen, setCreateModalOpen] = useState(false);

  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<DocumentStatus | "">("");
  const [selectedDocIdsByCollection, setSelectedDocIdsByCollection] = useState<
    Record<string, string[]>
  >({});
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [activeMessages, setActiveMessages] = useState<ChatMessageItem[]>([]);
  const [isChatStreaming, setIsChatStreaming] = useState(false);
  const [deletingDocumentId, setDeletingDocumentId] = useState<string | null>(null);

  const collectionsQuery = useCollections();
  const createCollectionMutation = useCreateCollection();
  const healthQuery = useHealth();

  const chatsQuery = useChats(activeCollectionId);
  const chatDetailQuery = useChatDetail(activeChatId);
  const createChatMutation = useCreateChat(activeCollectionId);
  const renameChatMutation = useRenameChat(activeCollectionId);
  const deleteChatMutation = useDeleteChat(activeCollectionId);

  const documentsQuery = useDocumentsInfinite({
    collectionId: activeCollectionId,
    status: statusFilter,
    q: searchQuery,
  });
  const uploadMutation = useUploadDocuments(activeCollectionId);
  const deleteMutation = useDeleteDocument(activeCollectionId);
  const pipelineEvents = usePipelineEvents(activeCollectionId, true);

  const collections = useMemo(
    () => collectionsQuery.data?.items ?? [],
    [collectionsQuery.data]
  );
  const activeCollection = useMemo(
    () => collections.find((c) => c.collection_id === activeCollectionId),
    [collections, activeCollectionId]
  );

  const chats = useMemo(() => chatsQuery.data?.items ?? [], [chatsQuery.data]);

  const documents = useMemo(
    () => documentsQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [documentsQuery.data]
  );

  const selectedDocumentIds = useMemo(
    () => selectedDocIdsByCollection[activeCollectionId] ?? [],
    [selectedDocIdsByCollection, activeCollectionId]
  );
  const selectedDocuments = useMemo(() => {
    const selectedSet = new Set(selectedDocumentIds);
    return documents.filter((d) => selectedSet.has(d.document_id));
  }, [documents, selectedDocumentIds]);

  // Hydrate persisted messages when selecting or refetching a chat (never clobbering active stream)
  useEffect(() => {
    if (!activeChatId || isChatStreaming) {
      return;
    }
    const detail = chatDetailQuery.data;
    if (detail && detail.chat_id === activeChatId) {
      setActiveMessages(detail.messages.map(mapPersistedMessage));
    }
  }, [activeChatId, chatDetailQuery.data, isChatStreaming]);

  const handleSelectCollection = (collectionId: string) => {
    setActiveCollectionId(collectionId);
    setActiveChatId(null);
    setActiveMessages([]);
    setSearchQuery("");
    setStatusFilter("");
  };

  const handleCreateCollection = async (payload: CollectionCreateRequest) => {
    const created = await createCollectionMutation.mutateAsync(payload);
    setActiveCollectionId(created.collection_id);
    setActiveChatId(null);
    setActiveMessages([]);
    return created;
  };

  const handleSelectChat = (chatId: string) => {
    setActiveTab("chat");
    if (chatId === activeChatId) {
      return;
    }
    setActiveChatId(chatId);
    const cached = queryClient.getQueryData<{ chat_id: string; messages: ChatMessage[] }>(
      chatDetailQueryKey(chatId)
    );
    setActiveMessages(cached ? cached.messages.map(mapPersistedMessage) : []);
  };

  const handleNewChat = () => {
    setActiveChatId(null);
    setActiveMessages([]);
    setActiveTab("chat");
  };

  const handleEnsureChat = async (): Promise<string> => {
    if (activeChatId) {
      return activeChatId;
    }
    const created = await createChatMutation.mutateAsync({});
    setActiveChatId(created.chat_id);
    return created.chat_id;
  };

  const handleTurnComplete = (completedChatId: string | null) => {
    void queryClient.invalidateQueries({ queryKey: chatsQueryKey(activeCollectionId) });
    if (completedChatId) {
      void queryClient.invalidateQueries({ queryKey: chatDetailQueryKey(completedChatId) });
    }
  };

  const handleRenameChat = async (chatId: string, title: string) => {
    await renameChatMutation.mutateAsync({ chatId, title });
  };

  const handleDeleteChat = async (chatId: string) => {
    await deleteChatMutation.mutateAsync(chatId);
    if (chatId === activeChatId) {
      setActiveChatId(null);
      setActiveMessages([]);
    }
  };

  const handleToggleSelectDocument = (documentId: string) => {
    setSelectedDocIdsByCollection((prev) => {
      const current = prev[activeCollectionId] ?? [];
      const exists = current.includes(documentId);
      return {
        ...prev,
        [activeCollectionId]: exists
          ? current.filter((id) => id !== documentId)
          : [...current, documentId],
      };
    });
  };

  const handleDeleteDocument = (documentId: string) => {
    setDeletingDocumentId(documentId);
    deleteMutation.mutate(documentId, {
      onSuccess: () => {
        setSelectedDocIdsByCollection((prev) => ({
          ...prev,
          [activeCollectionId]: (prev[activeCollectionId] ?? []).filter(
            (id) => id !== documentId
          ),
        }));
      },
      onSettled: () => {
        setDeletingDocumentId(null);
      },
    });
  };

  return (
    <div className="flex h-full bg-slate-50 text-slate-900">
      <Sidebar
        collections={collections}
        isLoadingCollections={collectionsQuery.isLoading}
        activeCollectionId={activeCollectionId}
        activeTab={activeTab}
        selectedDocumentCount={selectedDocumentIds.length}
        chats={chats}
        isLoadingChats={chatsQuery.isLoading}
        activeChatId={activeChatId}
        onSelectCollection={handleSelectCollection}
        onSelectTab={setActiveTab}
        onOpenCreateCollection={() => setCreateModalOpen(true)}
        onSelectChat={handleSelectChat}
        onNewChat={handleNewChat}
        onRenameChat={handleRenameChat}
        onDeleteChat={handleDeleteChat}
      />

      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <Header
          activeCollection={activeCollection}
          activeCollectionId={activeCollectionId}
          pipelineConnection={pipelineEvents.connectionState}
          health={healthQuery.data}
          isHealthLoading={healthQuery.isLoading}
          isHealthError={healthQuery.isError}
        />

        <main className="flex-1 overflow-hidden">
          {activeTab === "documents" ? (
            <div className="h-full overflow-y-auto p-6">
              <div className="mx-auto max-w-5xl space-y-6">
                <DocumentUploadZone
                  collectionId={activeCollectionId}
                  isUploading={uploadMutation.isPending}
                  onUpload={(files) => uploadMutation.mutateAsync(files)}
                />
                <DocumentTable
                  documents={documents}
                  isLoading={documentsQuery.isLoading}
                  isFetchingNextPage={documentsQuery.isFetchingNextPage}
                  hasNextPage={Boolean(documentsQuery.hasNextPage)}
                  searchQuery={searchQuery}
                  statusFilter={statusFilter}
                  selectedDocumentIds={selectedDocumentIds}
                  progressByDocId={pipelineEvents.progressByDocId}
                  errorByDocId={pipelineEvents.errorByDocId}
                  deletingDocumentId={deletingDocumentId}
                  onSearchChange={setSearchQuery}
                  onStatusFilterChange={setStatusFilter}
                  onToggleSelectDocument={handleToggleSelectDocument}
                  onLoadMore={() => void documentsQuery.fetchNextPage()}
                  onDeleteDocument={handleDeleteDocument}
                />
              </div>
            </div>
          ) : (
            <ChatWorkspace
              collectionId={activeCollectionId}
              chatId={activeChatId}
              messages={activeMessages}
              isLoadingThread={Boolean(activeChatId) && chatDetailQuery.isLoading}
              selectedDocuments={selectedDocuments}
              onEnsureChat={handleEnsureChat}
              onMessagesChange={setActiveMessages}
              onStreamingChange={setIsChatStreaming}
              onTurnComplete={handleTurnComplete}
              onNewChat={handleNewChat}
              onRemoveScopedDocument={handleToggleSelectDocument}
              onClearScope={() =>
                setSelectedDocIdsByCollection((prev) => ({
                  ...prev,
                  [activeCollectionId]: [],
                }))
              }
            />
          )}
        </main>
      </div>

      <CreateCollectionModal
        open={createModalOpen}
        isSubmitting={createCollectionMutation.isPending}
        onClose={() => setCreateModalOpen(false)}
        onSubmit={handleCreateCollection}
      />
    </div>
  );
}
