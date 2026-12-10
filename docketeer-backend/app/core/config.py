"""Application settings loaded via environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for docketeer-backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Docketeer RAG API"
    app_version: str = "1.0.0"
    debug: bool = False
    log_level: str = "INFO"

    # PostgreSQL
    database_url: str = "postgresql+asyncpg://docketeer:docketeer@localhost:5432/docketeer"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # Valkey / Redis 7
    redis_url: str = "redis://localhost:6379/0"

    # S3-compatible object storage (SeaweedFS in dev/on-prem, AWS S3 when endpoint is empty)
    s3_endpoint_url: str | None = "http://localhost:8333"
    s3_bucket: str = "docketeer-documents"
    s3_access_key: str = "docketeer"
    s3_secret_key: str = "docketeer-secret"
    s3_region: str = "us-east-1"

    # Optional Qdrant vector store (used for indexing, cleanup hook, and health checks)
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    qdrant_collection: str = "chunks_active"
    qdrant_prefer_grpc: bool = False
    qdrant_quantization_enabled: bool = True
    qdrant_upsert_batch_size: int = Field(default=128, ge=1, le=2048)
    qdrant_auto_switch_alias: bool = False

    # Dense embedding provider (OpenAI-compatible / Ollama / Infinity / TEI / vLLM / AWS Bedrock)
    embedding_provider: Literal["openai_compatible", "ollama", "bedrock"] = "openai_compatible"
    embedding_base_url: str | None = None
    embedding_model: str = "bge-m3"
    embedding_dimension: int = Field(default=1024, ge=1)
    embedding_api_key: str = "ollama"
    embedding_batch_size: int = Field(default=32, ge=1, le=512)
    embedding_concurrency: int = Field(default=2, ge=1)
    embedding_timeout_seconds: float = Field(default=60.0, gt=0)

    # Local CPU sparse BM25 encoder ("fastembed" for Qdrant/bm25, "hash_bm25" lightweight fallback)
    sparse_encoder: Literal["fastembed", "hash_bm25"] = "fastembed"

    # Operational limits aligned with contracts/openapi.yaml x-limits
    max_files_per_request: int = Field(default=10, ge=1)
    max_file_size_bytes: int = Field(default=52_428_800, ge=1)  # 50 MiB
    upload_chunk_size_bytes: int = Field(default=1_048_576, ge=4096)  # 1 MiB
    default_page_limit: int = Field(default=20, ge=1, le=100)
    max_page_limit: int = Field(default=100, ge=1)
    poll_retry_after_seconds: int = Field(default=2, ge=1)
    sse_heartbeat_seconds: float = Field(default=15.0, gt=0)
    sse_history_maxlen: int = Field(default=1000, ge=10)
    health_timeout_seconds: float = Field(default=3.0, gt=0)

    # Contract path override
    contract_path: str | None = None

    # Parse worker (Pool 1) & Docling selective OCR settings
    parse_worker_concurrency: int = Field(default=1, ge=1)
    parse_worker_batch_size: int = Field(default=4, ge=1)
    parse_worker_block_ms: int = Field(default=2000, ge=100)
    parse_worker_claim_idle_ms: int = Field(default=60_000, ge=1000)
    parse_worker_autoclaim_interval_seconds: float = Field(default=15.0, gt=0)
    parse_worker_max_attempts: int = Field(default=3, ge=1)
    parse_worker_lock_ttl_seconds: int = Field(default=30, ge=5)
    parse_worker_heartbeat_file: str = "/tmp/worker_parse_heartbeat"
    parse_worker_shutdown_grace_seconds: float = Field(default=45.0, gt=0)

    docling_ocr_mode: Literal["auto", "always", "never"] = "auto"
    docling_ocr_text_threshold: int = Field(default=25, ge=0)
    docling_artifacts_path: str | None = None
    chunk_max_tokens: int = Field(default=512, ge=64, le=4096)
    chunk_merge_peers: bool = True

    # Embed worker (Pool 2) settings
    embed_worker_concurrency: int = Field(default=2, ge=1)
    embed_worker_batch_size: int = Field(default=4, ge=1)
    embed_worker_block_ms: int = Field(default=2000, ge=100)
    embed_worker_claim_idle_ms: int = Field(default=60_000, ge=1000)
    embed_worker_autoclaim_interval_seconds: float = Field(default=15.0, gt=0)
    embed_worker_max_attempts: int = Field(default=3, ge=1)
    embed_worker_lock_ttl_seconds: int = Field(default=30, ge=5)
    embed_worker_heartbeat_file: str = "/tmp/worker_embed_heartbeat"
    embed_worker_shutdown_grace_seconds: float = Field(default=45.0, gt=0)

    # LLM provider (OpenAI-compatible: Ollama, vLLM, LiteLLM; or AWS Bedrock)
    llm_provider: Literal["openai_compatible", "bedrock"] = "openai_compatible"
    llm_base_url: str | None = None
    llm_model: str = "qwen2.5:3b"
    llm_api_key: str = "ollama"
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=1024, ge=64, le=16384)
    llm_timeout_seconds: float = Field(default=120.0, gt=0)

    # Reranker provider ("disabled", "flashrank" CPU ONNX, "http" Infinity/TEI, or "bedrock")
    reranker_provider: Literal["disabled", "flashrank", "http", "bedrock"] = "flashrank"
    reranker_model: str = "ms-marco-MultiBERT-L-12"
    flashrank_cache_dir: str | None = None
    reranker_base_url: str | None = None
    reranker_api_key: str = ""
    reranker_timeout_seconds: float = Field(default=15.0, gt=0)
    reranker_fallback_on_error: bool = True

    # AWS Bedrock / Cloud inference settings (uses default IAM/IRSA/Pod Identity chain)
    aws_region: str = "us-east-1"
    bedrock_endpoint_url: str | None = None

    # RAG retrieval & citation settings
    rag_retrieval_oversample_factor: int = Field(default=4, ge=1, le=10)
    rag_max_candidates: int = Field(default=50, ge=1, le=200)
    rag_excerpt_max_chars: int = Field(default=600, ge=100, le=4000)

    # Runtime hardening, CORS, rate limiting & observability
    cors_allowed_origins: str = ""
    security_headers_enabled: bool = True
    trust_proxy_headers: bool = False
    rate_limit_enabled: bool = False
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_upload_per_minute: int = Field(default=30, ge=1)
    rate_limit_query_per_minute: int = Field(default=60, ge=1)
    rate_limit_fail_open: bool = True
    metrics_enabled: bool = True

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS_ALLOWED_ORIGINS into a clean list."""
        if not self.cors_allowed_origins:
            return []
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]


settings = Settings()
