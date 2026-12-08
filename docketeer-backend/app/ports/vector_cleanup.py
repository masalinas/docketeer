"""VectorCleanupPort for cross-store deletion consistency."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID


class VectorCleanupPort(Protocol):
    """Port for removing indexed vector points when a document is deleted."""

    @property
    def is_enabled(self) -> bool:
        """Whether a vector store backend is configured."""
        ...

    async def delete_document_vectors(self, document_id: UUID) -> None:
        """Delete all vectors belonging to document_id idempotently."""
        ...

    async def health_check(self) -> None:
        """Raise an exception if the configured vector store is unreachable."""
        ...
