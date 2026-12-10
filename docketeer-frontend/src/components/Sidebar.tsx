import {
  BookOpen,
  FileText,
  FolderKanban,
  MessageSquare,
  MessageSquareText,
  MoreHorizontal,
  Pencil,
  Plus,
  SquarePen,
  Trash2,
} from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";

import { type ChatSummary, type Collection, MAX_CHAT_TITLE_LENGTH } from "../api/types";

export type WorkspaceTab = "chat" | "documents";

interface SidebarProps {
  collections: Collection[];
  isLoadingCollections: boolean;
  activeCollectionId: string;
  activeTab: WorkspaceTab;
  selectedDocumentCount: number;
  chats?: ChatSummary[];
  isLoadingChats?: boolean;
  activeChatId?: string | null;
  onSelectCollection: (collectionId: string) => void;
  onSelectTab: (tab: WorkspaceTab) => void;
  onOpenCreateCollection: () => void;
  onSelectChat?: (chatId: string) => void;
  onNewChat?: () => void;
  onRenameChat?: (chatId: string, title: string) => Promise<unknown> | void;
  onDeleteChat?: (chatId: string) => Promise<unknown> | void;
}

interface FloatingMenuState {
  chatId: string;
  top: number;
  left: number;
}

export function Sidebar({
  collections,
  isLoadingCollections,
  activeCollectionId,
  activeTab,
  selectedDocumentCount,
  chats = [],
  isLoadingChats = false,
  activeChatId = null,
  onSelectCollection,
  onSelectTab,
  onOpenCreateCollection,
  onSelectChat,
  onNewChat,
  onRenameChat,
  onDeleteChat,
}: SidebarProps) {
  const [openMenu, setOpenMenu] = useState<FloatingMenuState | null>(null);
  const [renamingChatId, setRenamingChatId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const menuRef = useRef<HTMLDivElement | null>(null);
  const renameInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (renamingChatId && renameInputRef.current) {
      renameInputRef.current.focus();
      renameInputRef.current.select();
    }
  }, [renamingChatId]);

  useEffect(() => {
    if (!openMenu) {
      return;
    }

    const handlePointerDown = (ev: MouseEvent) => {
      const target = ev.target as HTMLElement | null;
      if (menuRef.current?.contains(target)) {
        return;
      }
      if (target?.closest('[data-chat-menu-trigger="true"]')) {
        return;
      }
      setOpenMenu(null);
    };

    const handleKeyDown = (ev: globalThis.KeyboardEvent) => {
      if (ev.key === "Escape") {
        setOpenMenu(null);
      }
    };

    const handleScrollOrResize = () => {
      setOpenMenu(null);
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", handleScrollOrResize);
    window.addEventListener("scroll", handleScrollOrResize, true);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", handleScrollOrResize);
      window.removeEventListener("scroll", handleScrollOrResize, true);
    };
  }, [openMenu]);

  const handleToggleMenu = (chatId: string, buttonEl: HTMLButtonElement) => {
    if (openMenu?.chatId === chatId) {
      setOpenMenu(null);
      return;
    }
    const rect = buttonEl.getBoundingClientRect();
    const menuWidth = 148;
    const menuHeight = 84;
    const viewportW = window.innerWidth || 1024;
    const viewportH = window.innerHeight || 768;

    const preferredLeft = rect.right + 6;
    const left =
      preferredLeft + menuWidth <= viewportW - 8
        ? preferredLeft
        : Math.max(8, rect.left - menuWidth - 6);
    const top = Math.min(rect.top, Math.max(8, viewportH - menuHeight - 8));

    setOpenMenu({ chatId, top, left });
  };

  const startRename = (chat: ChatSummary) => {
    setOpenMenu(null);
    setRenamingChatId(chat.chat_id);
    setRenameDraft(chat.title);
  };

  const cancelRename = () => {
    setRenamingChatId(null);
    setRenameDraft("");
  };

  const commitRename = (chat: ChatSummary) => {
    const trimmed = renameDraft.trim();
    setRenamingChatId(null);
    setRenameDraft("");
    if (!trimmed || trimmed === chat.title) {
      return;
    }
    void onRenameChat?.(chat.chat_id, trimmed);
  };

  const handleRenameKeyDown = (ev: KeyboardEvent<HTMLInputElement>, chat: ChatSummary) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      commitRename(chat);
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      cancelRename();
    }
  };

  const activeMenuChat = openMenu
    ? chats.find((c) => c.chat_id === openMenu.chatId) ?? null
    : null;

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
                <div key={col.collection_id}>
                  <button
                    type="button"
                    onClick={() => {
                      setOpenMenu(null);
                      setRenamingChatId(null);
                      onSelectCollection(col.collection_id);
                    }}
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

                  {active && (
                    <div
                      aria-label={`Chats in ${col.name}`}
                      className="mt-1.5 mb-2 ml-2.5 space-y-1 border-l-2 border-slate-200 pl-2"
                    >
                      <button
                        type="button"
                        onClick={() => {
                          setOpenMenu(null);
                          setRenamingChatId(null);
                          onNewChat?.();
                        }}
                        className="flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-left text-xs font-medium text-indigo-600 transition-colors hover:bg-indigo-50"
                      >
                        <SquarePen className="h-3.5 w-3.5 shrink-0" />
                        <span>New chat</span>
                      </button>

                      {isLoadingChats && chats.length === 0 ? (
                        <p className="px-2 py-1 text-[11px] text-slate-400">Loading chats...</p>
                      ) : chats.length === 0 ? (
                        <p className="px-2 py-1 text-[11px] text-slate-400">No saved chats yet</p>
                      ) : (
                        chats.map((chat) => {
                          const isSelected = chat.chat_id === activeChatId;
                          const isRenaming = renamingChatId === chat.chat_id;
                          const isMenuOpen = openMenu?.chatId === chat.chat_id;

                          return (
                            <div
                              key={chat.chat_id}
                              className={`group flex items-center gap-1 rounded-md px-1.5 py-1 transition-colors ${
                                isSelected
                                  ? "bg-indigo-50 text-indigo-800"
                                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                              }`}
                            >
                              {isRenaming ? (
                                <input
                                  ref={renameInputRef}
                                  type="text"
                                  value={renameDraft}
                                  maxLength={MAX_CHAT_TITLE_LENGTH}
                                  aria-label="Rename chat title"
                                  onChange={(e) => setRenameDraft(e.target.value)}
                                  onKeyDown={(e) => handleRenameKeyDown(e, chat)}
                                  onBlur={() => commitRename(chat)}
                                  className="min-w-0 flex-1 rounded border border-indigo-400 bg-white px-1.5 py-0.5 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                                />
                              ) : (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setOpenMenu(null);
                                      onSelectChat?.(chat.chat_id);
                                    }}
                                    title={chat.title}
                                    className="flex min-w-0 flex-1 items-center gap-1.5 py-0.5 text-left text-xs"
                                  >
                                    <MessageSquare
                                      className={`h-3 w-3 shrink-0 ${
                                        isSelected ? "text-indigo-600" : "text-slate-400"
                                      }`}
                                    />
                                    <span
                                      className={`truncate ${
                                        isSelected ? "font-semibold" : "font-normal"
                                      }`}
                                    >
                                      {chat.title}
                                    </span>
                                  </button>

                                  <button
                                    type="button"
                                    data-chat-menu-trigger="true"
                                    aria-label={`Chat options for ${chat.title}`}
                                    aria-haspopup="menu"
                                    aria-expanded={isMenuOpen}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      handleToggleMenu(chat.chat_id, e.currentTarget);
                                    }}
                                    className={`shrink-0 rounded p-0.5 text-slate-400 transition-opacity hover:bg-slate-200/70 hover:text-slate-700 focus:opacity-100 ${
                                      isMenuOpen || isSelected
                                        ? "opacity-100"
                                        : "opacity-0 group-hover:opacity-100"
                                    }`}
                                  >
                                    <MoreHorizontal className="h-3.5 w-3.5" />
                                  </button>
                                </>
                              )}
                            </div>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Floating context menu (strictly Rename & Delete) */}
      {openMenu && activeMenuChat && (
        <div
          ref={menuRef}
          role="menu"
          aria-label={`Actions for ${activeMenuChat.title}`}
          style={{ top: openMenu.top, left: openMenu.left }}
          className="fixed z-50 w-36 rounded-xl border border-slate-200 bg-white p-1 shadow-lg ring-1 ring-slate-900/5"
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => startRename(activeMenuChat)}
            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-slate-700 hover:bg-slate-100 hover:text-slate-900"
          >
            <Pencil className="h-3.5 w-3.5 text-slate-500" />
            Rename
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              const idToDelete = activeMenuChat.chat_id;
              setOpenMenu(null);
              void onDeleteChat?.(idToDelete);
            }}
            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-rose-600 hover:bg-rose-50 hover:text-rose-700"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Delete
          </button>
        </div>
      )}
    </aside>
  );
}
