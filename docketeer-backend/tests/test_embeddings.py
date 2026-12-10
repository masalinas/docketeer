"""Unit tests for dense EmbeddingProvider and local CPU BM25 SparseEncoder adapters."""

from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.adapters.openai_embeddings import OpenAICompatibleEmbeddingProvider
from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.core.exceptions import EmbeddingFailedError, EmbeddingTransientError
from app.ports.embeddings import SparseVector


@pytest.mark.asyncio
async def test_openai_compatible_embedding_batches_and_preserves_order() -> None:
    calls: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/embeddings"
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        texts = body["input"]
        # Deliberately return out-of-order index entries to verify sorting
        data = [
            {"index": i, "embedding": [float(len(t)), float(i), 1.0, 0.5]}
            for i, t in reversed(list(enumerate(texts)))
        ]
        return httpx.Response(200, json={"data": data})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock-embed/v1",
        model="nomic-embed-text",
        dimension=4,
        api_key="test-key",
        batch_size=2,
        concurrency=2,
        client=client,
    )

    texts = ["a", "bb", "ccc", "dddd", "eeeee"]
    vectors = await provider.embed_documents(texts)

    assert len(calls) == 3  # ceil(5 / 2)
    assert len(vectors) == 5
    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert all(len(v) == 4 for v in vectors)

    q_vec = await provider.embed_query("hello!")
    assert q_vec == [6.0, 0.0, 1.0, 0.5]
    await client.aclose()


@pytest.mark.asyncio
async def test_native_ollama_embed_endpoint() -> None:
    seen_paths: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "nomic-embed-text"
        return httpx.Response(
            200,
            json={"embeddings": [[0.1, 0.2, 0.3] for _ in body["input"]]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://ollama-local:11434",
        model="nomic-embed-text",
        dimension=3,
        provider="ollama",
        client=client,
    )

    vectors = await provider.embed_documents(["first", "second"])
    assert vectors == [[0.1, 0.2, 0.3], [0.1, 0.2, 0.3]]
    await provider.health_check()
    assert seen_paths == ["/api/embed", "/api/tags"]
    await client.aclose()


@pytest.mark.asyncio
async def test_embedding_dimension_mismatch_raises_permanent_error() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]},  # expected 4
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock/v1",
        model="nomic-embed-text",
        dimension=4,
        client=client,
    )

    with pytest.raises(EmbeddingFailedError, match="dimension mismatch"):
        await provider.embed_documents(["chunk"])
    await client.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [429, 500, 502, 503])
async def test_embedding_transient_http_statuses(status_code: int) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text="overloaded")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock/v1",
        model="nomic-embed-text",
        dimension=4,
        client=client,
    )

    with pytest.raises(EmbeddingTransientError):
        await provider.embed_documents(["chunk"])
    await client.aclose()


@pytest.mark.asyncio
async def test_embedding_400_raises_permanent_error() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="invalid model")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock/v1",
        model="unknown-model",
        dimension=4,
        client=client,
    )

    with pytest.raises(EmbeddingFailedError):
        await provider.embed_documents(["chunk"])
    await client.aclose()


@pytest.mark.asyncio
async def test_embedding_timeout_raises_transient_error() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock/v1",
        model="nomic-embed-text",
        dimension=4,
        client=client,
    )

    with pytest.raises(EmbeddingTransientError, match="network/timeout"):
        await provider.embed_documents(["chunk"])
    await client.aclose()


@pytest.mark.asyncio
async def test_embedding_bounded_concurrency() -> None:
    active = 0
    peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        body = json.loads(request.content.decode("utf-8"))
        active -= 1
        return httpx.Response(
            200,
            json={
                "data": [{"index": i, "embedding": [1.0, 2.0]} for i in range(len(body["input"]))]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock/v1",
        model="nomic-embed-text",
        dimension=2,
        batch_size=1,
        concurrency=2,
        client=client,
    )

    vectors = await provider.embed_documents(["a", "b", "c", "d", "e", "f"])
    assert len(vectors) == 6
    assert peak <= 2
    await client.aclose()


@pytest.mark.asyncio
async def test_embedding_health_check_openai_compatible() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "nomic-embed-text"}]})
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock/v1",
        model="nomic-embed-text",
        dimension=4,
        client=client,
    )
    await provider.health_check()
    await client.aclose()


@pytest.mark.asyncio
async def test_hash_bm25_sparse_encoder_is_deterministic_and_sorted() -> None:
    encoder = FastEmbedSparseEncoder(mode="hash_bm25")
    vectors = await encoder.encode_documents(
        [
            "Termination notice requires 30 days notice under Section 4.",
            "Confidentiality obligations survive termination.",
        ]
    )
    assert len(vectors) == 2
    for vec in vectors:
        assert isinstance(vec, SparseVector)
        assert len(vec.indices) > 0
        assert len(vec.indices) == len(vec.values)
        assert vec.indices == sorted(set(vec.indices))
        assert all(v > 0 for v in vec.values)

    # Repeated encoding produces identical indices and weights
    q1 = await encoder.encode_query("termination notice")
    q2 = await encoder.encode_query("termination notice")
    assert q1 == q2
    # Shared terms between query and first document overlap
    assert set(q1.indices).issubset(set(vectors[0].indices))


@pytest.mark.asyncio
async def test_fastembed_mode_falls_back_gracefully_when_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "fastembed", None)
    encoder = FastEmbedSparseEncoder(mode="fastembed", fallback_to_hash=True)
    vec = await encoder.encode_query("hybrid search bm25")
    assert encoder.effective_mode == "hash_bm25"
    assert len(vec.indices) == 3


@pytest.mark.asyncio
async def test_fastembed_mode_raises_when_strict_and_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "fastembed", None)
    encoder = FastEmbedSparseEncoder(mode="fastembed", fallback_to_hash=False)
    with pytest.raises(ImportError):
        await encoder.encode_query("hybrid search bm25")
    assert encoder.effective_mode == "fastembed"


@pytest.mark.asyncio
async def test_fastembed_mode_uses_fastembed_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeSparseModel:
        def __init__(self, model_name: str) -> None:
            self.model_name = model_name

        def embed(self, texts: list[str]) -> list[Any]:
            return [SimpleNamespace(indices=[9, 2], values=[0.4, 1.2]) for _ in texts]

        def query_embed(self, text: str) -> list[Any]:
            return [SimpleNamespace(indices=[5, 1], values=[0.7, 1.5])]

    fake_module = SimpleNamespace(SparseTextEmbedding=FakeSparseModel)
    monkeypatch.setitem(sys.modules, "fastembed", fake_module)

    encoder = FastEmbedSparseEncoder(mode="fastembed", model_name="Qdrant/bm25")
    docs = await encoder.encode_documents(["hello world"])
    assert docs == [SparseVector(indices=[2, 9], values=[1.2, 0.4])]
    q = await encoder.encode_query("hello")
    assert q == SparseVector(indices=[1, 5], values=[1.5, 0.7])
