"""Persistent chat session and message models matching contracts/openapi.yaml."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.core.constants import COLLECTION_ID_PATTERN, DEFAULT_COLLECTION_ID
from app.models.common import Error
from app.models.query import QueryUsage, SourceCitation

DEFAULT_CHAT_TITLE = "New chat"
MAX_CHAT_TITLE_LENGTH = 200


class ChatCreateRequest(BaseModel):
    """Request payload to create a new persisted chat session."""

    collection_id: str = Field(default=DEFAULT_COLLECTION_ID, pattern=COLLECTION_ID_PATTERN)
    title: str | None = Field(default=None, max_length=MAX_CHAT_TITLE_LENGTH)

    @field_validator("title")
    @classmethod
    def _normalize_optional_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class ChatRenameRequest(BaseModel):
    """Request payload to rename an existing persisted chat session."""

    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_CHAT_TITLE_LENGTH,
        ),
    ]


class ChatSummary(BaseModel):
    """Summary metadata for a persisted chat session."""

    chat_id: UUID
    collection_id: str = Field(..., pattern=COLLECTION_ID_PATTERN)
    title: str = Field(..., min_length=1, max_length=MAX_CHAT_TITLE_LENGTH)
    message_count: int = Field(..., ge=0)
    created_at: datetime
    updated_at: datetime


class ChatListResponse(BaseModel):
    """Ordered list of persisted chats belonging to a collection."""

    items: list[ChatSummary]


class ChatMessage(BaseModel):
    """Single persisted user or assistant turn belonging to a chat thread."""

    message_id: UUID
    role: Literal["user", "assistant"]
    content: str
    sources: list[SourceCitation] = Field(default_factory=list)
    model: str | None = None
    usage: QueryUsage | None = None
    error: Error | None = None
    created_at: datetime


class ChatDetail(ChatSummary):
    """Persisted chat metadata paired with its complete ordered message history."""

    messages: list[ChatMessage]
