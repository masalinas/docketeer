"""QueueBackend port for durable asynchronous ingestion queues."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID


class QueueBackend(Protocol):
    """Port for enqueueing asynchronous ingestion jobs."""

    async def enqueue_parse_job(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        s3_key: str,
        filename: str,
        content_type: str,
        sha256: str,
    ) -> str:
        """Append a parse job to stream:parse and return its message ID."""
        ...

    async def enqueue_embed_job(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        chunks_s3_key: str,
        chunk_count: int,
        filename: str,
    ) -> str:
        """Append an embed job to stream:embed and return its message ID."""
        ...

    async def health_check(self) -> None:
        """Raise an exception if the message broker is unreachable."""
        ...
