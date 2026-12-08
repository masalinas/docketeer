import { AlertCircle, CheckCircle2, CopyCheck, Loader2, UploadCloud } from "lucide-react";
import { type ChangeEvent, type DragEvent, useRef, useState } from "react";

import { ApiError } from "../api/client";
import {
  type DocumentUploadItem,
  type DocumentUploadResponse,
  MAX_FILES_PER_REQUEST,
  SUPPORTED_EXTENSIONS,
} from "../api/types";
import { validateUploadFiles } from "../utils/uploadValidation";

interface DocumentUploadZoneProps {
  collectionId: string;
  isUploading: boolean;
  onUpload: (files: File[]) => Promise<DocumentUploadResponse>;
}

const ACCEPT_ATTR = SUPPORTED_EXTENSIONS.map((ext) => `.${ext}`).join(",");

export function DocumentUploadZone({
  collectionId,
  isUploading,
  onUpload,
}: DocumentUploadZoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [recentItems, setRecentItems] = useState<DocumentUploadItem[]>([]);

  const handleFiles = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    setErrorMessage(null);
    const validationErr = validateUploadFiles(files);
    if (validationErr) {
      setErrorMessage(validationErr);
      return;
    }

    try {
      const response = await onUpload(files);
      setRecentItems(response.items);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Upload failed unexpectedly.");
      }
    } finally {
      if (inputRef.current) {
        inputRef.current.value = "";
      }
    }
  };

  const handleDrop = (ev: DragEvent<HTMLDivElement>) => {
    ev.preventDefault();
    setDragging(false);
    if (ev.dataTransfer.files && ev.dataTransfer.files.length > 0) {
      void handleFiles(ev.dataTransfer.files);
    }
  };

  const handleChange = (ev: ChangeEvent<HTMLInputElement>) => {
    if (ev.target.files && ev.target.files.length > 0) {
      void handleFiles(ev.target.files);
    }
  };

  return (
    <div className="space-y-3">
      <div
        onDragOver={(ev) => {
          ev.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-7 text-center transition-colors ${
          dragging
            ? "border-indigo-500 bg-indigo-50/70"
            : "border-slate-300 bg-white hover:border-slate-400"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPT_ATTR}
          onChange={handleChange}
          aria-label="Upload documents"
          className="hidden"
        />
        <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
          {isUploading ? (
            <Loader2 className="h-5 w-5 animate-spin" />
          ) : (
            <UploadCloud className="h-5 w-5" />
          )}
        </div>
        <p className="text-sm font-medium text-slate-900">
          Drop documents into <span className="font-mono text-indigo-700">{collectionId}</span> or{" "}
          <button
            type="button"
            disabled={isUploading}
            onClick={() => inputRef.current?.click()}
            className="font-semibold text-indigo-600 underline decoration-indigo-300 underline-offset-2 hover:text-indigo-700 disabled:opacity-50"
          >
            browse files
          </button>
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Up to {MAX_FILES_PER_REQUEST} files per batch, max 50 MiB each · PDF, DOCX, PPTX, TXT, MD,
          PNG, JPG
        </p>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorMessage}</span>
        </div>
      )}

      {recentItems.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-700">Last upload batch</span>
            <button
              type="button"
              onClick={() => setRecentItems([])}
              className="text-[11px] text-slate-400 hover:text-slate-600"
            >
              Dismiss
            </button>
          </div>
          <ul className="space-y-1.5">
            {recentItems.map((item) => (
              <li
                key={`${item.document_id}-${item.filename}`}
                className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-1.5 text-xs"
              >
                <span className="truncate font-medium text-slate-800">{item.filename}</span>
                {item.deduplicated ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-sky-100 px-2 py-0.5 text-[11px] font-medium text-sky-800">
                    <CopyCheck className="h-3 w-3" />
                    Deduplicated ({item.status})
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
                    <CheckCircle2 className="h-3 w-3" />
                    Queued
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
