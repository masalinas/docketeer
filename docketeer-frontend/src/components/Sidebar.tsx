import { BookOpen, FileText, FolderKanban, MessageSquareText, Plus } from "lucide-react";

import type { Collection } from "../api/types";

export type WorkspaceTab = "chat" | "documents";

interface SidebarProps {
  collections: Collection[];
  isLoadingCollections: boolean;
  activeCollectionId: string;
  activeTab: WorkspaceTab;
  selectedDocumentCount: number;
  onSelectCollection: (collectionId: string) => void;
  onSelectTab: (tab: WorkspaceTab) => void;
  onOpenCreateCollection: () => void;
}

export function Sidebar({
  collections,
  isLoadingCollections,
  activeCollectionId,
  activeTab,
  selectedDocumentCount,
  onSelectCollection,
  onSelectTab,
  onOpenCreateCollection,
}: SidebarProps) {
  return (
    <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-4 py-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
          <BookOpen className="h-4 w-4" />
        </div>
        <div>
          <span className="block text-sm font-bold tracking-tight text-slate-900">Docketeer</span>
          <span className="block text-[11px] text-slate-500">Private RAG Platform</span>
        </div>
      </div>

      <nav className="space-y-1 border-b border-slate-200 p-3" aria-label="Primary workspace views">
        <button
          type="button"
          onClick={() => onSelectTab("chat")}
          className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
            activeTab === "chat"
              ? "bg-indigo-50 text-indigo-700"
              : "text-slate-700 hover:bg-slate-100"
          }`}
        >
          <span className="flex items-center gap-2.5">
            <MessageSquareText className="h-4 w-4" />
            RAG Chat
          </span>
          {selectedDocumentCount > 0 && (
            <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
              {selectedDocumentCount} scoped
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => onSelectTab("documents")}
          className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
            activeTab === "documents"
              ? "bg-indigo-50 text-indigo-700"
              : "text-slate-700 hover:bg-slate-100"
          }`}
        >
          <FileText className="h-4 w-4" />
          Documents
        </button>
      </nav>

      <div className="flex flex-1 flex-col overflow-hidden p-3">
        <div className="mb-2 flex items-center justify-between px-1">
          <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            <FolderKanban className="h-3.5 w-3.5" />
            Collections
          </span>
          <button
            type="button"
            onClick={onOpenCreateCollection}
            aria-label="New collection"
            className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50"
          >
            <Plus className="h-3.5 w-3.5" />
            New
          </button>
        </div>

        <div className="flex-1 space-y-1 overflow-y-auto">
          {isLoadingCollections && collections.length === 0 ? (
            <p className="px-2 py-3 text-xs text-slate-400">Loading collections...</p>
          ) : (
            collections.map((col) => {
              const active = col.collection_id === activeCollectionId;
              return (
                <button
                  key={col.collection_id}
                  type="button"
                  onClick={() => onSelectCollection(col.collection_id)}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs transition-colors ${
                    active
                      ? "bg-slate-900 font-semibold text-white"
                      : "font-medium text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  <span className="truncate">{col.name}</span>
                  <span
                    className={`ml-2 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      active ? "bg-slate-700 text-slate-100" : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {col.document_count}
                  </span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </aside>
  );
}
