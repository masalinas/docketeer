"""Hexagonal ports for dense embedding providers and local CPU sparse BM25 encoders."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SparseVector:
    """Sparse lexical vector representation compatible with Qdrant IDF indexing."""

    indices: list[int]
    values: list[float]

    def __post_init__(self) -> None:
        if len(self.indices) != len(self.values):
            raise ValueError(
                f"SparseVector indices ({len(self.indices)}) and values ({len(self.values)}) "
                "must have equal length."
            )


class EmbeddingProvider(Protocol):
    """Port for dense vector embedding generation (shared by ingestion and retrieval)."""

    @property
    def model_name(self) -> str:
        """Configured embedding model identifier."""
        ...

    @property
    def dimension(self) -> int:
        """Expected dense vector dimensionality."""
        ...

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Generate dense vectors for a batch of document chunks in input order."""
        ...

    async def embed_query(self, text: str) -> list[float]:
        """Generate a dense vector for a single search query."""
        ...

    async def health_check(self) -> None:
        """Verify reachability of the upstream embedding server."""
        ...


class SparseEncoder(Protocol):
    """Port for local CPU sparse lexical vector encoding (e.g., BM25)."""

    async def encode_documents(self, texts: list[str]) -> list[SparseVector]:
        """Encode document chunks into sparse lexical vectors in input order."""
        ...

    async def encode_query(self, text: str) -> SparseVector:
        """Encode a single search query into a sparse lexical vector."""
        ...
