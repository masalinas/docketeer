"""Shared platform constants for streams, consumer groups, collections, and S3 keys."""

from __future__ import annotations

import re

API_V1_PREFIX = "/api/v1"

# Built-in default collection
DEFAULT_COLLECTION_ID = "default"
DEFAULT_COLLECTION_NAME = "Default"
DEFAULT_COLLECTION_DESCRIPTION = "Built-in default document collection."
COLLECTION_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"
COLLECTION_ID_REGEX = re.compile(COLLECTION_ID_PATTERN)

# Two-pool ingestion Redis Streams & Consumer Groups (shared with Changes 03 and 04)
STREAM_PARSE = "stream:parse"
STREAM_PARSE_DEAD = "stream:parse:dead"
GROUP_PARSE_WORKERS = "workers:parse"

STREAM_EMBED = "stream:embed"
STREAM_EMBED_DEAD = "stream:embed:dead"
GROUP_EMBED_WORKERS = "workers:embed"

# Real-time pipeline SSE Pub/Sub channel and bounded replay stream
CHANNEL_PIPELINE_EVENTS = "events:pipeline"
STREAM_EVENTS_HISTORY = "events:history"

# Supported upload extensions and canonical MIME types
SUPPORTED_EXTENSIONS: tuple[str, ...] = ("pdf", "docx", "pptx", "txt", "md", "png", "jpg")
EXTENSION_TO_MIME: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain",
    "md": "text/markdown",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
}


def raw_s3_key(collection_id: str, document_id: str, filename: str) -> str:
    """Deterministic S3 object key for raw uploaded file bytes."""
    return f"raw/{collection_id}/{document_id}/{filename}"


def raw_s3_prefix(collection_id: str, document_id: str) -> str:
    """S3 prefix containing raw uploaded objects for a document."""
    return f"raw/{collection_id}/{document_id}/"


# Distributed lock key prefixes
LOCK_PREFIX_PARSE = "doc:lock:parse"
LOCK_PREFIX_EMBED = "doc:lock:embed"


def parsed_s3_prefix(document_id: str) -> str:
    """S3 prefix containing parsed markdown/JSON/chunk artifacts for a document."""
    return f"parsed/{document_id}/"


def parsed_md_key(document_id: str) -> str:
    """S3 object key for parsed Markdown export."""
    return f"parsed/{document_id}/document.md"


def parsed_json_key(document_id: str) -> str:
    """S3 object key for structured Docling JSON export."""
    return f"parsed/{document_id}/document.json"


def parsed_chunks_key(document_id: str) -> str:
    """S3 object key for canonical JSONL chunks consumed by worker-embed."""
    return f"parsed/{document_id}/chunks.jsonl"
