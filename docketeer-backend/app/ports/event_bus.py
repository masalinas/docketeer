"""EventBus port for real-time pipeline SSE events and replay."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.models.common import DocumentStatus, Error


@dataclass(frozen=True)
class SSEMessage:
    """Serialized Server-Sent Event frame."""

    event: str
    data: str
    event_id: str | None = None


class EventBus(Protocol):
    """Port for publishing and streaming real-time ingestion events."""

    async def publish_status_changed(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus | None,
        status: DocumentStatus,
        error: Error | None = None,
    ) -> str:
        """Publish a document.status_changed event and return its event_id."""
        ...

    async def publish_progress(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        stage: DocumentStatus,
        processed_units: int,
        total_units: int,
    ) -> str:
        """Publish a document.progress event and return its event_id."""
        ...

    def subscribe(
        self,
        *,
        collection_id: str | None = None,
        last_event_id: str | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[SSEMessage]:
        """Yield replayed and live SSE events filtered by optional collection_id."""
        ...
