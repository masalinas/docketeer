import { X } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError } from "../api/client";
import type { Collection, CollectionCreateRequest } from "../api/types";

interface CreateCollectionModalProps {
  open: boolean;
  isSubmitting: boolean;
  onClose: () => void;
  onSubmit: (payload: CollectionCreateRequest) => Promise<Collection>;
}

export function CreateCollectionModal({
  open,
  isSubmitting,
  onClose,
  onSubmit,
}: CreateCollectionModalProps) {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [description, setDescription] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (!open) {
    return null;
  }

  const handleSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setErrorMessage(null);
    const trimmedName = name.trim();
    if (!trimmedName) {
      setErrorMessage("Collection name is required.");
      return;
    }

    const payload: CollectionCreateRequest = {
      name: trimmedName,
      collection_id: slug.trim() || null,
      description: description.trim() || null,
    };

    try {
      await onSubmit(payload);
      setName("");
      setSlug("");
      setDescription("");
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else if (err instanceof Error) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Failed to create collection.");
      }
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="create-collection-title"
    >
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 id="create-collection-title" className="text-base font-semibold text-slate-900">
            Create Collection
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={(ev) => void handleSubmit(ev)} className="space-y-4">
          <div>
            <label
              htmlFor="collection-name-input"
              className="mb-1 block text-xs font-medium text-slate-700"
            >
              Name *
            </label>
            <input
              id="collection-name-input"
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Legal & Compliance"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <div>
            <label
              htmlFor="collection-slug-input"
              className="mb-1 block text-xs font-medium text-slate-700"
            >
              Slug ID (optional)
            </label>
            <input
              id="collection-slug-input"
              type="text"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              placeholder="legal"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
            <p className="mt-1 text-[11px] text-slate-500">
              Lowercase letters, numbers, hyphens or underscores. Auto-generated if omitted.
            </p>
          </div>

          <div>
            <label
              htmlFor="collection-desc-input"
              className="mb-1 block text-xs font-medium text-slate-700"
            >
              Description (optional)
            </label>
            <textarea
              id="collection-desc-input"
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Master service agreements, NDAs, and policy manuals."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          {errorMessage && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              {errorMessage}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isSubmitting ? "Creating..." : "Create"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
