"""DocumentParser port and canonical parsed chunk/result models."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

ProgressCallback = Callable[[int, int], Awaitable[None]]


class ParsedChunk(BaseModel):
    """Canonical structure-aware chunk persisted to parsed/{document_id}/chunks.jsonl."""

    chunk_index: int = Field(..., ge=0)
    document_id: UUID
    collection_id: str
    filename: str
    page_number: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None)
    text: str = Field(..., min_length=1)
    contextualized_text: str = Field(..., min_length=1)
    token_count: int = Field(..., ge=1)
    char_count: int = Field(..., ge=1)


@dataclass(frozen=True)
class ParseResult:
    """Output of parsing and chunking a single document."""

    page_count: int | None
    markdown: str
    document_json: dict[str, Any]
    chunks: list[ParsedChunk]
    ocr_pages: int
    parser_engine: str


class DocumentParser(Protocol):
    """Port abstracting local document parsing, selective OCR, and structural chunking."""

    async def parse_and_chunk(
        self,
        data: bytes,
        *,
        filename: str,
        content_type: str,
        document_id: UUID,
        collection_id: str,
        on_progress: ProgressCallback | None = None,
    ) -> ParseResult:
        """Parse raw document bytes and return Markdown, structured JSON, and contextual chunks."""
        ...
