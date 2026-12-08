"""Real-time pipeline SSE event models matching contracts/openapi.yaml."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.common import DocumentStatus, Error


class DocumentStatusChangedEvent(BaseModel):
    """SSE payload emitted when a document changes lifecycle stage."""

    event: Literal["document.status_changed"] = "document.status_changed"
    event_id: str
    timestamp: datetime
    document_id: UUID
    collection_id: str
    previous_status: DocumentStatus | None = Field(default=None)
    status: DocumentStatus
    error: Error | None = Field(default=None)


class DocumentProgressEvent(BaseModel):
    """SSE payload emitted during long-running parsing or embedding stages."""

    event: Literal["document.progress"] = "document.progress"
    event_id: str
    timestamp: datetime
    document_id: UUID
    collection_id: str
    stage: DocumentStatus
    processed_units: int = Field(..., ge=0)
    total_units: int = Field(..., ge=1)
    percent: float = Field(..., ge=0, le=100)


class HeartbeatEvent(BaseModel):
    """Periodic SSE keepalive heartbeat payload."""

    event: Literal["heartbeat"] = "heartbeat"
    timestamp: datetime
    server_time_ms: int = Field(..., ge=0)


PipelineEvent = DocumentStatusChangedEvent | DocumentProgressEvent | HeartbeatEvent
