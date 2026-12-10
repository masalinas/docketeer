"""Domain exceptions mapped to contract HTTP status codes and ErrorCode values."""

from __future__ import annotations

from typing import Any

from app.models.common import Error, ErrorCode


class DocketeerError(Exception):
    """Base application error serialized to the contract Error envelope."""

    status_code: int = 500
    code: ErrorCode = ErrorCode.INTERNAL_ERROR

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details
        self.headers = headers or {}

    def to_error_model(self) -> Error:
        """Convert exception to contract Error schema."""
        return Error(code=self.code, message=self.message, details=self.details)


class ValidationDomainError(DocketeerError):
    status_code = 422
    code = ErrorCode.VALIDATION_ERROR


class InvalidFileTypeError(DocketeerError):
    status_code = 415
    code = ErrorCode.INVALID_FILE_TYPE


class FileTooLargeError(DocketeerError):
    status_code = 413
    code = ErrorCode.FILE_TOO_LARGE


class TooManyFilesError(DocketeerError):
    status_code = 413
    code = ErrorCode.TOO_MANY_FILES


class EmptyFileError(DocketeerError):
    status_code = 400
    code = ErrorCode.EMPTY_FILE


class EncryptedDocumentError(DocketeerError):
    status_code = 400
    code = ErrorCode.ENCRYPTED_DOCUMENT


class InvalidCursorError(DocketeerError):
    status_code = 400
    code = ErrorCode.INVALID_CURSOR


class CollectionNotFoundError(DocketeerError):
    status_code = 404
    code = ErrorCode.COLLECTION_NOT_FOUND


class CollectionAlreadyExistsError(DocketeerError):
    status_code = 409
    code = ErrorCode.COLLECTION_ALREADY_EXISTS


class DocumentNotFoundError(DocketeerError):
    status_code = 404
    code = ErrorCode.DOCUMENT_NOT_FOUND


class ChatNotFoundError(DocketeerError):
    status_code = 404
    code = ErrorCode.CHAT_NOT_FOUND


class RateLimitedError(DocketeerError):
    status_code = 429
    code = ErrorCode.RATE_LIMITED


class VectorStoreUnavailableError(DocketeerError):
    status_code = 503
    code = ErrorCode.VECTOR_STORE_UNAVAILABLE


class ModelUnavailableError(DocketeerError):
    status_code = 503
    code = ErrorCode.MODEL_UNAVAILABLE


class ServiceUnavailableError(DocketeerError):
    status_code = 503
    code = ErrorCode.INTERNAL_ERROR


class ParserFailedError(DocketeerError):
    """Permanent parsing error (corrupt payload, empty extraction, unsupported layout)."""

    status_code = 422
    code = ErrorCode.PARSER_FAILED


class ParserTransientError(DocketeerError):
    """Transient parsing/infrastructure error eligible for retry up to MAX_ATTEMPTS."""

    status_code = 503
    code = ErrorCode.PARSER_FAILED


class EmbeddingFailedError(DocketeerError):
    """Permanent embedding error (4xx client error, dimension mismatch, corrupt chunks)."""

    status_code = 422
    code = ErrorCode.EMBEDDING_FAILED


class EmbeddingTransientError(DocketeerError):
    """Transient embedding error (429 rate-limit, 5xx, timeout) eligible for retry."""

    status_code = 503
    code = ErrorCode.EMBEDDING_FAILED
