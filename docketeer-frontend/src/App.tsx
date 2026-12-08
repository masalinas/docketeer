import { useMemo, useState } from "react";

import type { CollectionCreateRequest, DocumentStatus } from "./api/types";
import { type ChatMessageItem, ChatWorkspace } from "./components/ChatWorkspace";
import { CreateCollectionModal } from "./components/CreateCollectionModal";
import { DocumentTable } from "./components/DocumentTable";
import { DocumentUploadZone } from "./components/DocumentUploadZone";
import { Header } from "./components/Header";
import { Sidebar, type WorkspaceTab } from "./components/Sidebar";
import { useCollections, useCreateCollection } from "./hooks/useCollections";
import {
  useDeleteDocument,
  useDocumentsInfinite,
  useUploadDocuments,
} from "./hooks/useDocuments";
import { useHealth } from "./hooks/useHealth";
import { usePipelineEvents } from "./hooks/usePipelineEvents";

export function App() {
  const [activeCollectionId, setActiveCollectionId] = useState("default");
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("chat");
  const [createModalOpen, setCreateModalOpen] = useState(false);

  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<DocumentStatus | "">("");
  const [selectedDocIdsByCollection, setSelectedDocIdsByCollection] = useState<
    Record<string, string[]>
  >({});
  const [messagesByCollection, setMessagesByCollection] = useState<
    Record<string, ChatMessageItem[]>
  >({});
  const [deletingDocumentId, setDeletingDocumentId] = useState<string | null>(null);

  const collectionsQuery = useCollections();
  const createCollectionMutation = useCreateCollection();
  const healthQuery = useHealth();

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

  const activeMessages = useMemo(
    () => messagesByCollection[activeCollectionId] ?? [],
    [messagesByCollection, activeCollectionId]
  );

  const handleSelectCollection = (collectionId: string) => {
    setActiveCollectionId(collectionId);
    setSearchQuery("");
    setStatusFilter("");
  };

  const handleCreateCollection = async (payload: CollectionCreateRequest) => {
    const created = await createCollectionMutation.mutateAsync(payload);
    setActiveCollectionId(created.collection_id);
    return created;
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
        onSelectCollection={handleSelectCollection}
        onSelectTab={setActiveTab}
        onOpenCreateCollection={() => setCreateModalOpen(true)}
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
              messages={activeMessages}
              selectedDocuments={selectedDocuments}
              onMessagesChange={(updater) =>
                setMessagesByCollection((prev) => ({
                  ...prev,
                  [activeCollectionId]: updater(prev[activeCollectionId] ?? []),
                }))
              }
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
