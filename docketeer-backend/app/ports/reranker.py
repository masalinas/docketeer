"""Hexagonal RerankerProvider port for scoring retrieved hybrid candidates."""

from __future__ import annotations

from typing import Protocol

from app.ports.vector_store import RetrievedChunk


class RerankerProvider(Protocol):
    """Port abstracting cross-encoder reranking over hybrid search candidates."""

    @property
    def is_enabled(self) -> bool:
        """Whether an active reranker model is configured (False for NoopReranker)."""
        ...

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
    ) -> list[RetrievedChunk]:
        """Score candidates against `query` and return at most `top_k` descending by score."""
        ...

    async def health_check(self) -> None:
        """Verify reachability or local readiness of the reranker backend."""
        ...
