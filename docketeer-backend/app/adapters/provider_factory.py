"""Unified configuration-driven factory for EmbeddingProvider, LLMProvider, and RerankerProvider."""

from __future__ import annotations

import inspect

from app.adapters.bedrock_embeddings import BedrockEmbeddingProvider
from app.adapters.bedrock_llm import BedrockLLMProvider
from app.adapters.bedrock_reranker import BedrockRerankerProvider
from app.adapters.openai_embeddings import OpenAICompatibleEmbeddingProvider
from app.adapters.openai_llm import OpenAICompatibleLLMProvider
from app.adapters.rerankers import FlashRankReranker, HttpRerankerProvider, NoopReranker
from app.core.config import Settings
from app.ports.embeddings import EmbeddingProvider
from app.ports.llm import LLMProvider
from app.ports.reranker import RerankerProvider


def build_embedding_provider(
    cfg: Settings,
    *,
    default_base_url: str | None = None,
) -> EmbeddingProvider | None:
    """Instantiate the configured EmbeddingProvider (OpenAI-compatible, Ollama, or AWS Bedrock)."""
    if cfg.embedding_provider == "bedrock":
        return BedrockEmbeddingProvider(
            model=cfg.embedding_model,
            dimension=cfg.embedding_dimension,
            region=cfg.aws_region,
            endpoint_url=cfg.bedrock_endpoint_url,
            batch_size=cfg.embedding_batch_size,
            concurrency=cfg.embedding_concurrency,
            timeout_seconds=cfg.embedding_timeout_seconds,
        )

    base_url = cfg.embedding_base_url or default_base_url
    if not base_url:
        return None
    return OpenAICompatibleEmbeddingProvider(
        base_url=base_url,
        model=cfg.embedding_model,
        dimension=cfg.embedding_dimension,
        provider=cfg.embedding_provider,
        api_key=cfg.embedding_api_key,
        batch_size=cfg.embedding_batch_size,
        concurrency=cfg.embedding_concurrency,
        timeout_seconds=cfg.embedding_timeout_seconds,
    )


def build_llm_provider(cfg: Settings) -> LLMProvider | None:
    """Instantiate the configured LLMProvider (OpenAI-compatible or AWS Bedrock)."""
    if cfg.llm_provider == "bedrock":
        return BedrockLLMProvider(
            model=cfg.llm_model,
            region=cfg.aws_region,
            endpoint_url=cfg.bedrock_endpoint_url,
            timeout_seconds=cfg.llm_timeout_seconds,
        )

    if not cfg.llm_base_url:
        return None
    return OpenAICompatibleLLMProvider(
        base_url=cfg.llm_base_url,
        model=cfg.llm_model,
        api_key=cfg.llm_api_key,
        timeout_seconds=cfg.llm_timeout_seconds,
    )


def build_reranker_provider(cfg: Settings) -> RerankerProvider:
    """Instantiate the configured RerankerProvider (disabled, flashrank, http, or bedrock)."""
    if cfg.reranker_provider == "bedrock":
        return BedrockRerankerProvider(
            model=cfg.reranker_model,
            region=cfg.aws_region,
            endpoint_url=cfg.bedrock_endpoint_url,
            timeout_seconds=cfg.reranker_timeout_seconds,
        )
    if cfg.reranker_provider == "flashrank":
        return FlashRankReranker(
            model_name=cfg.reranker_model,
            cache_dir=cfg.flashrank_cache_dir,
            fallback_to_noop=cfg.reranker_fallback_on_error,
        )
    if cfg.reranker_provider == "http" and cfg.reranker_base_url:
        return HttpRerankerProvider(
            base_url=cfg.reranker_base_url,
            model=cfg.reranker_model,
            api_key=cfg.reranker_api_key,
            timeout_seconds=cfg.reranker_timeout_seconds,
        )
    return NoopReranker()


async def close_if_closable(obj: object | None) -> None:
    """Close an adapter cleanly if it exposes a `close()` method."""
    if obj is None:
        return
    close_fn = getattr(obj, "close", None)
    if callable(close_fn):
        result = close_fn()
        if inspect.isawaitable(result):
            await result
