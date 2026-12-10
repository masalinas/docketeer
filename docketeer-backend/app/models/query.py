"""RAG query and citation models matching contracts/openapi.yaml."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.constants import COLLECTION_ID_PATTERN, DEFAULT_COLLECTION_ID
from app.models.common import Error


class QueryHistoryMessage(BaseModel):
    """Prior conversation turn for multi-turn RAG queries."""

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class QueryRequest(BaseModel):
    """RAG query request payload."""

    query: str = Field(..., min_length=1, max_length=4000)
    collection_id: str = Field(default=DEFAULT_COLLECTION_ID, pattern=COLLECTION_ID_PATTERN)
    chat_id: UUID | None = Field(default=None)
    document_ids: list[UUID] | None = Field(default=None, max_length=100)
    top_k: int = Field(default=6, ge=1, le=20)
    stream: bool = Field(default=True)
    history: list[QueryHistoryMessage] = Field(default_factory=list, max_length=20)


class SourceCitation(BaseModel):
    """Verifiable chunk provenance returned with answers."""

    document_id: UUID
    filename: str
    page_number: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None)
    excerpt: str
    score: float
    chunk_index: int = Field(..., ge=0)


class QueryUsage(BaseModel):
    """Token usage and end-to-end latency telemetry."""

    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    latency_ms: int = Field(..., ge=0)


class QueryResponse(BaseModel):
    """Synchronous JSON RAG query response."""

    query_id: UUID
    answer: str
    sources: list[SourceCitation]
    model: str
    usage: QueryUsage


class QuerySourcesEvent(BaseModel):
    """SSE event carrying retrieved citations."""

    event: Literal["sources"] = "sources"
    query_id: UUID
    sources: list[SourceCitation]


class QueryTokenEvent(BaseModel):
    """SSE event carrying an incremental generated token delta."""

    event: Literal["token"] = "token"
    delta: str
    index: int = Field(..., ge=0)


class QueryDoneEvent(BaseModel):
    """Terminal SSE event emitted on successful stream completion."""

    event: Literal["done"] = "done"
    query_id: UUID
    finish_reason: Literal["stop", "length"]
    model: str
    usage: QueryUsage


class QueryErrorEvent(BaseModel):
    """Terminal SSE event emitted on mid-stream error."""

    event: Literal["error"] = "error"
    error: Error


QueryStreamEvent = QuerySourcesEvent | QueryTokenEvent | QueryDoneEvent | QueryErrorEvent
