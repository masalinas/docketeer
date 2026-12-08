"""Document API models matching contracts/openapi.yaml."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.common import DocumentStatus, Error


class DocumentUploadItem(BaseModel):
    """Per-file acceptance result returned by POST /api/v1/documents."""

    document_id: UUID
    filename: str
    collection_id: str
    status: DocumentStatus
    deduplicated: bool


class DocumentUploadResponse(BaseModel):
    """Batch upload acknowledgement."""

    items: list[DocumentUploadItem] = Field(..., min_length=1)


class DocumentListItem(BaseModel):
    """Summary metadata item returned in paginated listings."""

    document_id: UUID
    collection_id: str
    filename: str
    content_type: str
    file_size_bytes: int = Field(..., ge=1)
    status: DocumentStatus
    page_count: int | None = Field(default=None, ge=0)
    chunk_count: int | None = Field(default=None, ge=0)
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Cursor-paginated list of documents."""

    items: list[DocumentListItem]
    next_cursor: str | None = Field(default=None)
    has_more: bool


class DocumentDetail(BaseModel):
    """Full document metadata and ingestion diagnostics."""

    document_id: UUID
    collection_id: str
    filename: str
    content_type: str
    file_size_bytes: int = Field(..., ge=1)
    sha256: str = Field(..., pattern=r"^[a-f0-9]{64}$")
    status: DocumentStatus
    page_count: int | None = Field(default=None, ge=0)
    chunk_count: int | None = Field(default=None, ge=0)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = Field(default=None)
    error: Error | None = Field(default=None)


class DocumentStatusResponse(BaseModel):
    """Lightweight polling status payload."""

    document_id: UUID
    status: DocumentStatus
    progress: float | None = Field(default=None, ge=0, le=100)
    updated_at: datetime
    error: Error | None = Field(default=None)
