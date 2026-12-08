"""Hexagonal VectorStore port and hybrid ChunkPoint model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.ports.embeddings import SparseVector


@dataclass(frozen=True)
class ChunkPoint:
    """Hybrid dense + sparse chunk vector record ready for vector store indexing."""

    document_id: UUID
    collection_id: str
    chunk_index: int
    filename: str
    page_number: int | None
    section: str | None
    text: str
    contextualized_text: str
    token_count: int
    char_count: int
    dense_vector: list[float]
    sparse_vector: SparseVector


@dataclass(frozen=True)
class RetrievedChunk:
    """Retrieved document chunk with relevance score and citation provenance."""

    document_id: UUID
    collection_id: str
    chunk_index: int
    filename: str
    page_number: int | None
    section: str | None
    text: str
    contextualized_text: str
    score: float


class VectorStore(Protocol):
    """Port abstracting hybrid collection provisioning, atomic versioned upserts, and cleanup."""

    @property
    def active_collection_name(self) -> str:
        """Logical active alias name (e.g., `chunks_active`)."""
        ...

    @property
    def physical_collection_name(self) -> str:
        """Model-versioned physical collection name (e.g., `chunks_nomic_embed_text_768`)."""
        ...

    async def ensure_collection(self, dimension: int) -> None:
        """Idempotently provision physical collection, payload indexes, and active alias."""
        ...

    async def upsert_document_chunks(
        self,
        *,
        document_id: UUID,
        points: list[ChunkPoint],
        ingestion_version: str,
    ) -> int:
        """Upsert versioned chunk points in batches and remove stale prior-version points."""
        ...

    async def delete_document_vectors(self, document_id: UUID) -> None:
        """Delete all indexed points belonging to `document_id`."""
        ...

    async def hybrid_search(
        self,
        *,
        dense_vector: list[float],
        sparse_vector: SparseVector,
        collection_id: str,
        document_ids: list[UUID] | None = None,
        limit: int = 24,
    ) -> list[RetrievedChunk]:
        """Run fused dense+sparse RRF retrieval scoped to `collection_id` and optional `document_ids`."""
        ...

    async def health_check(self) -> None:
        """Verify reachability of the backing vector database."""
        ...
