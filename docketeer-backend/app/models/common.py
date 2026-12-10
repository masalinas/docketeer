"""Shared enums and unified Error envelope matching contracts/openapi.yaml."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ErrorCode(StrEnum):
    """Machine-readable error codes matching contracts/openapi.yaml."""

    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_FILE_TYPE = "INVALID_FILE_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    TOO_MANY_FILES = "TOO_MANY_FILES"
    EMPTY_FILE = "EMPTY_FILE"
    ENCRYPTED_DOCUMENT = "ENCRYPTED_DOCUMENT"
    INVALID_CURSOR = "INVALID_CURSOR"
    COLLECTION_NOT_FOUND = "COLLECTION_NOT_FOUND"
    COLLECTION_ALREADY_EXISTS = "COLLECTION_ALREADY_EXISTS"
    DOCUMENT_NOT_FOUND = "DOCUMENT_NOT_FOUND"
    CHAT_NOT_FOUND = "CHAT_NOT_FOUND"
    RATE_LIMITED = "RATE_LIMITED"
    PARSER_FAILED = "PARSER_FAILED"
    EMBEDDING_FAILED = "EMBEDDING_FAILED"
    VECTOR_STORE_UNAVAILABLE = "VECTOR_STORE_UNAVAILABLE"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class Error(BaseModel):
    """Unified 4xx/5xx error response envelope."""

    code: ErrorCode
    message: str
    details: dict[str, Any] | None = Field(default=None)


class DocumentStatus(StrEnum):
    """7-stage asynchronous document ingestion lifecycle."""

    queued = "queued"
    parsing = "parsing"
    chunking = "chunking"
    embedding = "embedding"
    indexing = "indexing"
    ready = "ready"
    failed = "failed"


TERMINAL_DOCUMENT_STATUSES: frozenset[DocumentStatus] = frozenset(
    {DocumentStatus.ready, DocumentStatus.failed}
)
