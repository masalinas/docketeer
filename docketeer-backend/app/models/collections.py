"""Collection API models matching contracts/openapi.yaml."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.core.constants import COLLECTION_ID_PATTERN


class Collection(BaseModel):
    """Logical document collection."""

    collection_id: str = Field(..., pattern=COLLECTION_ID_PATTERN)
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    document_count: int = Field(..., ge=0)
    created_at: datetime


class CollectionCreateRequest(BaseModel):
    """Request payload to create a collection."""

    collection_id: str | None = Field(default=None, pattern=COLLECTION_ID_PATTERN)
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class CollectionListResponse(BaseModel):
    """Envelope listing available collections."""

    items: list[Collection]
