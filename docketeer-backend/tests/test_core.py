"""Unit tests for core config, constants, exceptions, and contract path resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core import constants
from app.core.config import Settings
from app.core.contract import resolve_contract_path
from app.core.exceptions import (
    CollectionAlreadyExistsError,
    CollectionNotFoundError,
    DocketeerError,
    DocumentNotFoundError,
    EmbeddingFailedError,
    EmbeddingTransientError,
    EmptyFileError,
    EncryptedDocumentError,
    FileTooLargeError,
    InvalidCursorError,
    InvalidFileTypeError,
    ModelUnavailableError,
    ParserFailedError,
    ParserTransientError,
    RateLimitedError,
    TooManyFilesError,
    ValidationDomainError,
    VectorStoreUnavailableError,
)
from app.models.common import ErrorCode


def test_settings_defaults_align_with_contract_limits() -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.max_files_per_request == 10
    assert cfg.max_file_size_bytes == 52_428_800
    assert cfg.default_page_limit == 20
    assert cfg.max_page_limit == 100
    assert cfg.poll_retry_after_seconds == 2
    assert cfg.sse_heartbeat_seconds == 15.0
    assert cfg.embedding_provider == "openai_compatible"
    assert cfg.embedding_model == "bge-m3"
    assert cfg.embedding_dimension == 1024
    assert cfg.embedding_batch_size == 32
    assert cfg.embedding_concurrency == 2
    assert cfg.qdrant_quantization_enabled is True
    assert cfg.qdrant_upsert_batch_size == 128
    assert cfg.qdrant_auto_switch_alias is False
    assert cfg.embed_worker_concurrency == 2
    assert cfg.embed_worker_max_attempts == 3
    assert cfg.embed_worker_heartbeat_file == "/tmp/worker_embed_heartbeat"
    assert cfg.llm_provider == "openai_compatible"
    assert cfg.llm_model == "qwen2.5:3b"
    assert cfg.llm_temperature == 0.1
    assert cfg.llm_max_tokens == 1024
    assert cfg.reranker_provider == "flashrank"
    assert cfg.reranker_model == "ms-marco-MultiBERT-L-12"
    assert cfg.flashrank_cache_dir is None
    assert cfg.reranker_fallback_on_error is True
    assert cfg.rag_retrieval_oversample_factor == 4
    assert cfg.rag_max_candidates == 50
    assert cfg.rag_excerpt_max_chars == 600
    assert cfg.aws_region == "us-east-1"
    assert cfg.bedrock_endpoint_url is None

    bedrock_cfg = Settings(
        llm_provider="bedrock",
        embedding_provider="bedrock",
        reranker_provider="bedrock",
        aws_region="eu-west-1",
    )
    assert bedrock_cfg.llm_provider == "bedrock"
    assert bedrock_cfg.embedding_provider == "bedrock"
    assert bedrock_cfg.reranker_provider == "bedrock"
    assert bedrock_cfg.aws_region == "eu-west-1"


def test_constants_and_s3_keys() -> None:
    assert constants.STREAM_PARSE == "stream:parse"
    assert constants.STREAM_EMBED == "stream:embed"
    assert constants.STREAM_PARSE_DEAD == "stream:parse:dead"
    assert constants.STREAM_EMBED_DEAD == "stream:embed:dead"
    assert constants.CHANNEL_PIPELINE_EVENTS == "events:pipeline"
    assert constants.STREAM_EVENTS_HISTORY == "events:history"
    assert constants.raw_s3_key("legal", "doc-1", "msa.pdf") == "raw/legal/doc-1/msa.pdf"
    assert constants.raw_s3_prefix("legal", "doc-1") == "raw/legal/doc-1/"
    assert constants.parsed_s3_prefix("doc-1") == "parsed/doc-1/"
    assert constants.parsed_md_key("doc-1") == "parsed/doc-1/document.md"
    assert constants.parsed_json_key("doc-1") == "parsed/doc-1/document.json"
    assert constants.parsed_chunks_key("doc-1") == "parsed/doc-1/chunks.jsonl"
    assert constants.LOCK_PREFIX_PARSE == "doc:lock:parse"
    assert constants.LOCK_PREFIX_EMBED == "doc:lock:embed"
    assert constants.GROUP_EMBED_WORKERS == "workers:embed"


@pytest.mark.parametrize(
    ("exc", "expected_status", "expected_code"),
    [
        (ValidationDomainError("bad"), 422, ErrorCode.VALIDATION_ERROR),
        (InvalidFileTypeError("bad"), 415, ErrorCode.INVALID_FILE_TYPE),
        (FileTooLargeError("big"), 413, ErrorCode.FILE_TOO_LARGE),
        (TooManyFilesError("many"), 413, ErrorCode.TOO_MANY_FILES),
        (EmptyFileError("empty"), 400, ErrorCode.EMPTY_FILE),
        (EncryptedDocumentError("enc"), 400, ErrorCode.ENCRYPTED_DOCUMENT),
        (InvalidCursorError("cur"), 400, ErrorCode.INVALID_CURSOR),
        (CollectionNotFoundError("nf"), 404, ErrorCode.COLLECTION_NOT_FOUND),
        (CollectionAlreadyExistsError("dup"), 409, ErrorCode.COLLECTION_ALREADY_EXISTS),
        (DocumentNotFoundError("nf"), 404, ErrorCode.DOCUMENT_NOT_FOUND),
        (RateLimitedError("rl"), 429, ErrorCode.RATE_LIMITED),
        (VectorStoreUnavailableError("vs"), 503, ErrorCode.VECTOR_STORE_UNAVAILABLE),
        (ModelUnavailableError("llm"), 503, ErrorCode.MODEL_UNAVAILABLE),
        (ParserFailedError("bad"), 422, ErrorCode.PARSER_FAILED),
        (ParserTransientError("retry"), 503, ErrorCode.PARSER_FAILED),
        (EmbeddingFailedError("bad"), 422, ErrorCode.EMBEDDING_FAILED),
        (EmbeddingTransientError("retry"), 503, ErrorCode.EMBEDDING_FAILED),
    ],
)
def test_exception_to_error_model(
    exc: DocketeerError, expected_status: int, expected_code: ErrorCode
) -> None:
    assert exc.status_code == expected_status
    err = exc.to_error_model()
    assert err.code == expected_code
    assert err.message == exc.message


def test_resolve_contract_path_sibling_and_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    resolved = resolve_contract_path()
    assert resolved.is_file()
    assert resolved.name == "openapi.yaml"

    fake_contract = tmp_path / "custom.yaml"
    fake_contract.write_text("openapi: 3.1.0\n", encoding="utf-8")
    monkeypatch.setenv("CONTRACT_PATH", str(fake_contract))
    assert resolve_contract_path() == fake_contract.resolve()
