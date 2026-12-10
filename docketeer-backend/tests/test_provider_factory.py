"""Unit tests for the unified configuration-driven provider factory across all 3 deployment tiers."""

from __future__ import annotations

import pytest

from app.adapters.bedrock_embeddings import BedrockEmbeddingProvider
from app.adapters.bedrock_llm import BedrockLLMProvider
from app.adapters.bedrock_reranker import BedrockRerankerProvider
from app.adapters.openai_embeddings import OpenAICompatibleEmbeddingProvider
from app.adapters.openai_llm import OpenAICompatibleLLMProvider
from app.adapters.provider_factory import (
    build_embedding_provider,
    build_llm_provider,
    build_reranker_provider,
    close_if_closable,
)
from app.adapters.rerankers import FlashRankReranker, HttpRerankerProvider, NoopReranker
from app.core.config import Settings


@pytest.mark.asyncio
async def test_provider_factory_dev_cpu_tier() -> None:
    cfg = Settings(
        embedding_provider="openai_compatible",
        embedding_base_url="http://localhost:11434/v1",
        llm_provider="openai_compatible",
        llm_base_url="http://localhost:11434/v1",
        reranker_provider="disabled",
    )
    emb = build_embedding_provider(cfg)
    llm = build_llm_provider(cfg)
    reranker = build_reranker_provider(cfg)

    assert isinstance(emb, OpenAICompatibleEmbeddingProvider)
    assert isinstance(llm, OpenAICompatibleLLMProvider)
    assert isinstance(reranker, NoopReranker)
    await close_if_closable(emb)
    await close_if_closable(llm)
    await close_if_closable(reranker)


@pytest.mark.asyncio
async def test_provider_factory_onprem_gpu_vllm_infinity_tier() -> None:
    cfg = Settings(
        embedding_provider="openai_compatible",
        embedding_base_url="http://infinity:7997",
        embedding_model="BAAI/bge-m3",
        embedding_dimension=1024,
        llm_provider="openai_compatible",
        llm_base_url="http://vllm:8000/v1",
        llm_model="Qwen/Qwen2.5-14B-Instruct-AWQ",
        reranker_provider="http",
        reranker_base_url="http://infinity:7997",
        reranker_model="BAAI/bge-reranker-v2-m3",
    )
    emb = build_embedding_provider(cfg)
    llm = build_llm_provider(cfg)
    reranker = build_reranker_provider(cfg)

    assert isinstance(emb, OpenAICompatibleEmbeddingProvider)
    assert emb.dimension == 1024
    assert isinstance(llm, OpenAICompatibleLLMProvider)
    assert isinstance(reranker, HttpRerankerProvider)
    await close_if_closable(emb)
    await close_if_closable(llm)
    await close_if_closable(reranker)


@pytest.mark.asyncio
async def test_provider_factory_aws_bedrock_tier_without_base_urls() -> None:
    cfg = Settings(
        aws_region="eu-west-1",
        embedding_provider="bedrock",
        embedding_base_url=None,
        embedding_model="amazon.titan-embed-text-v2:0",
        embedding_dimension=1024,
        llm_provider="bedrock",
        llm_base_url=None,
        llm_model="anthropic.claude-3-5-sonnet-20241022-v2:0",
        reranker_provider="bedrock",
        reranker_model="cohere.rerank-v3-5:0",
    )
    emb = build_embedding_provider(cfg)
    llm = build_llm_provider(cfg)
    reranker = build_reranker_provider(cfg)

    assert isinstance(emb, BedrockEmbeddingProvider)
    assert isinstance(llm, BedrockLLMProvider)
    assert isinstance(reranker, BedrockRerankerProvider)
    assert reranker.model_arn == "arn:aws:bedrock:eu-west-1::foundation-model/cohere.rerank-v3-5:0"
    await close_if_closable(emb)
    await close_if_closable(llm)
    await close_if_closable(reranker)


def test_provider_factory_flashrank_and_unconfigured_defaults() -> None:
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        embedding_provider="openai_compatible",
        embedding_base_url=None,
        llm_provider="openai_compatible",
        llm_base_url=None,
        reranker_provider="flashrank",
        flashrank_cache_dir="/cache/flashrank",
    )
    assert build_embedding_provider(cfg) is None
    assert build_llm_provider(cfg) is None
    reranker = build_reranker_provider(cfg)
    assert isinstance(reranker, FlashRankReranker)
    assert reranker.cache_dir == "/cache/flashrank"
