import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { DocumentListItem } from "../api/types";
import { validateUploadFiles } from "../utils/uploadValidation";
import { DocumentTable } from "./DocumentTable";
import { DocumentUploadZone } from "./DocumentUploadZone";

const SAMPLE_DOCS: DocumentListItem[] = [
  {
    document_id: "11111111-1111-1111-1111-111111111111",
    collection_id: "legal",
    filename: "msa-2026.pdf",
    content_type: "application/pdf",
    file_size_bytes: 204_800,
    status: "embedding",
    page_count: 14,
    chunk_count: null,
    created_at: "2026-12-08T16:10:00Z",
    updated_at: "2026-12-08T16:10:20Z",
  },
  {
    document_id: "22222222-2222-2222-2222-222222222222",
    collection_id: "legal",
    filename: "nda.md",
    content_type: "text/markdown",
    file_size_bytes: 4096,
    status: "ready",
    page_count: 1,
    chunk_count: 4,
    created_at: "2026-12-08T16:00:00Z",
    updated_at: "2026-12-08T16:00:10Z",
  },
];

describe("DocumentUploadZone", () => {
  it("validates unsupported extensions, batch size > 10, and oversized files client-side", () => {
    const badExt = new File(["bin"], "malware.exe", { type: "application/octet-stream" });
    expect(validateUploadFiles([badExt])).toMatch(/Unsupported file type/i);

    const eleven = Array.from(
      { length: 11 },
      (_, i) => new File(["hello"], `doc_${i}.txt`, { type: "text/plain" })
    );
    expect(validateUploadFiles(eleven)).toMatch(/at most 10 files/i);

    const huge = new File(["x"], "huge.pdf", { type: "application/pdf" });
    Object.defineProperty(huge, "size", { value: 60 * 1024 * 1024 });
    expect(validateUploadFiles([huge])).toMatch(/50 MiB/i);
  });

  it("uploads valid files and shows queued vs deduplicated badges, rejecting invalid files without calling API", async () => {
    const onUpload = vi.fn().mockResolvedValueOnce({
      items: [
        {
          document_id: "doc-1",
          filename: "new.md",
          collection_id: "legal",
          status: "queued",
          deduplicated: false,
        },
        {
          document_id: "doc-2",
          filename: "dup.pdf",
          collection_id: "legal",
          status: "ready",
          deduplicated: true,
        },
      ],
    });

    render(<DocumentUploadZone collectionId="legal" isUploading={false} onUpload={onUpload} />);
    const input = screen.getByLabelText(/Upload documents/i) as HTMLInputElement;

    // Unsupported file rejected without calling onUpload
    const badFile = new File(["x"], "script.exe", { type: "application/octet-stream" });
    fireEvent.change(input, { target: { files: [badFile] } });
    expect(await screen.findByRole("alert")).toHaveTextContent(/Unsupported file type/i);
    expect(onUpload).not.toHaveBeenCalled();

    // Valid batch uploads and renders deduplication feedback
    const f1 = new File(["# New"], "new.md", { type: "text/markdown" });
    const f2 = new File(["%PDF"], "dup.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [f1, f2] } });

    expect(await screen.findByText("Queued")).toBeInTheDocument();
    expect(screen.getByText("Deduplicated (ready)")).toBeInTheDocument();
    expect(onUpload).toHaveBeenCalledTimes(1);
  });
});

describe("DocumentTable", () => {
  it("renders live SSE progress, supports scope checkboxes, pagination, and confirmed delete", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    const onLoadMore = vi.fn();
    const onDelete = vi.fn();
    const onSearch = vi.fn();

    render(
      <DocumentTable
        documents={SAMPLE_DOCS}
        isLoading={false}
        isFetchingNextPage={false}
        hasNextPage={true}
        searchQuery=""
        statusFilter=""
        selectedDocumentIds={[SAMPLE_DOCS[1]!.document_id]}
        progressByDocId={{
          [SAMPLE_DOCS[0]!.document_id]: {
            stage: "embedding",
            percent: 62.5,
            processedUnits: 10,
            totalUnits: 16,
          },
        }}
        errorByDocId={{}}
        deletingDocumentId={null}
        onSearchChange={onSearch}
        onStatusFilterChange={vi.fn()}
        onToggleSelectDocument={onToggle}
        onLoadMore={onLoadMore}
        onDeleteDocument={onDelete}
      />
    );

    expect(screen.getByText("63% (10/16)")).toBeInTheDocument();

    // Toggle chat scope checkbox
    await user.click(screen.getByLabelText(/Select msa-2026\.pdf for chat/i));
    expect(onToggle).toHaveBeenCalledWith(SAMPLE_DOCS[0]!.document_id);

    // Search input
    await user.type(screen.getByLabelText(/Search documents/i), "nda");
    expect(onSearch).toHaveBeenCalled();

    // Load more pagination
    await user.click(screen.getByRole("button", { name: /Load more/i }));
    expect(onLoadMore).toHaveBeenCalledTimes(1);

    // 2-step confirmed delete
    await user.click(screen.getByLabelText(/Delete nda\.md/i));
    expect(onDelete).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Confirm delete/i }));
    expect(onDelete).toHaveBeenCalledWith(SAMPLE_DOCS[1]!.document_id);
  });
});
