import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import type { Collection, HealthResponse } from "../api/types";
import { CreateCollectionModal } from "./CreateCollectionModal";
import { HealthBadge } from "./HealthBadge";
import { Sidebar } from "./Sidebar";

const SAMPLE_COLLECTIONS: Collection[] = [
  {
    collection_id: "default",
    name: "Default",
    description: "Built-in default document collection.",
    document_count: 3,
    created_at: "2026-12-08T16:00:00Z",
  },
  {
    collection_id: "legal",
    name: "Legal & Compliance",
    description: "Contracts and NDAs.",
    document_count: 12,
    created_at: "2026-12-08T16:05:00Z",
  },
];

function buildHealth(
  status: HealthResponse["status"],
  overrides?: Partial<HealthResponse["dependencies"]>
): HealthResponse {
  return {
    status,
    version: "1.0.0",
    timestamp: "2026-12-08T18:00:00Z",
    dependencies: {
      postgres: { status: "ok", latency_ms: 2.0, message: null },
      redis: { status: "ok", latency_ms: 1.1, message: null },
      s3: { status: "ok", latency_ms: 4.5, message: null },
      qdrant: { status: "ok", latency_ms: 3.2, message: null },
      embeddings: { status: "ok", latency_ms: 9.0, message: null },
      llm: { status: "ok", latency_ms: 14.0, message: null },
      reranker: { status: "disabled", latency_ms: null, message: "Disabled" },
      ...overrides,
    },
  };
}

describe("Shell components: Sidebar, CreateCollectionModal, and HealthBadge", () => {
  it("switches active collections and opens creation modal", async () => {
    const user = userEvent.setup();
    const onSelectCollection = vi.fn();
    const onOpenCreate = vi.fn();

    render(
      <Sidebar
        collections={SAMPLE_COLLECTIONS}
        isLoadingCollections={false}
        activeCollectionId="default"
        activeTab="chat"
        selectedDocumentCount={2}
        onSelectCollection={onSelectCollection}
        onSelectTab={vi.fn()}
        onOpenCreateCollection={onOpenCreate}
      />
    );

    expect(screen.getByText("2 scoped")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Legal & Compliance/i }));
    expect(onSelectCollection).toHaveBeenCalledWith("legal");

    await user.click(screen.getByRole("button", { name: /New collection/i }));
    expect(onOpenCreate).toHaveBeenCalledTimes(1);
  });

  it("submits new collection and preserves input on 409 conflict error", async () => {
    const user = userEvent.setup();
    const onSubmit = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError(409, "COLLECTION_ALREADY_EXISTS", "Collection 'legal' already exists.")
      )
      .mockResolvedValueOnce({
        collection_id: "security",
        name: "Security",
        description: null,
        document_count: 0,
        created_at: "2026-12-08T18:10:00Z",
      });
    const onClose = vi.fn();

    render(
      <CreateCollectionModal
        open={true}
        isSubmitting={false}
        onClose={onClose}
        onSubmit={onSubmit}
      />
    );

    const nameInput = screen.getByLabelText(/Name \*/i);
    const slugInput = screen.getByLabelText(/Slug ID/i);
    await user.type(nameInput, "Legal");
    await user.type(slugInput, "legal");
    await user.click(screen.getByRole("button", { name: /^Create$/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Collection 'legal' already exists."
    );
    // Input preserved after 409
    expect(nameInput).toHaveValue("Legal");
    expect(slugInput).toHaveValue("legal");
    expect(onClose).not.toHaveBeenCalled();

    // Update slug and succeed
    await user.clear(nameInput);
    await user.type(nameInput, "Security");
    await user.clear(slugInput);
    await user.type(slugInput, "security");
    await user.click(screen.getByRole("button", { name: /^Create$/i }));

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("renders ok, degraded, and unhealthy health states with all 7 dependencies", async () => {
    const user = userEvent.setup();

    const { rerender } = render(
      <HealthBadge
        health={buildHealth("ok", {
          reranker: { status: "ok", latency_ms: 5.0, message: null },
        })}
        isLoading={false}
        isError={false}
      />
    );
    expect(screen.getByText("System Healthy")).toBeInTheDocument();

    rerender(<HealthBadge health={buildHealth("degraded")} isLoading={false} isError={false} />);
    expect(screen.getByText("System Degraded")).toBeInTheDocument();

    rerender(
      <HealthBadge
        health={buildHealth("unhealthy", {
          qdrant: { status: "unavailable", latency_ms: null, message: "Connection refused" },
        })}
        isLoading={false}
        isError={false}
      />
    );
    expect(screen.getByText("System Unhealthy")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /System health diagnostics/i }));
    const dialog = screen.getByRole("dialog", { name: /Dependency health details/i });
    expect(dialog).toHaveTextContent("postgres");
    expect(dialog).toHaveTextContent("redis");
    expect(dialog).toHaveTextContent("s3");
    expect(dialog).toHaveTextContent("qdrant");
    expect(dialog).toHaveTextContent("embeddings");
    expect(dialog).toHaveTextContent("llm");
    expect(dialog).toHaveTextContent("reranker");
    expect(dialog).toHaveTextContent("Connection refused");
  });
});
