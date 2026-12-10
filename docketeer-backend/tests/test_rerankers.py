"""Unit tests for NoopReranker, FlashRankReranker, and HttpRerankerProvider."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.adapters.rerankers import FlashRankReranker, HttpRerankerProvider, NoopReranker
from app.core.exceptions import ModelUnavailableError
from app.ports.vector_store import RetrievedChunk


def _make_candidates(count: int = 4) -> list[RetrievedChunk]:
    doc_id = uuid4()
    return [
        RetrievedChunk(
            document_id=doc_id,
            collection_id="default",
            chunk_index=i,
            filename=f"doc_{i}.pdf",
            page_number=i + 1,
            section=f"Sec {i}",
            text=f"Chunk text number {i}",
            contextualized_text=f"Sec {i}\nChunk text number {i}",
            score=float(count - i) * 0.1,
        )
        for i in range(count)
    ]


@pytest.mark.asyncio
async def test_noop_reranker_preserves_order_and_truncates() -> None:
    reranker = NoopReranker()
    assert reranker.is_enabled is False
    candidates = _make_candidates(4)
    top = await reranker.rerank(query="test", candidates=candidates, top_k=2)
    assert [c.chunk_index for c in top] == [0, 1]
    await reranker.health_check()


@pytest.mark.asyncio
async def test_flashrank_reranker_scores_and_sorts_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeRerankRequest:
        def __init__(self, *, query: str, passages: list[dict[str, Any]]) -> None:
            self.query = query
            self.passages = passages

    class FakeRanker:
        seen_kwargs: dict[str, Any] = {}

        def __init__(self, *, model_name: str, cache_dir: str | None = None) -> None:
            self.model_name = model_name
            self.cache_dir = cache_dir
            FakeRanker.seen_kwargs = {"model_name": model_name, "cache_dir": cache_dir}

        def rerank(self, req: FakeRerankRequest) -> list[dict[str, Any]]:
            # Rank chunk 2 highest, then chunk 0, then chunk 1
            return [
                {"id": 1, "score": 0.2},
                {"id": 2, "score": 0.95},
                {"id": 0, "score": 0.7},
            ]

    fake_mod = SimpleNamespace(Ranker=FakeRanker, RerankRequest=FakeRerankRequest)
    monkeypatch.setitem(sys.modules, "flashrank", fake_mod)

    reranker = FlashRankReranker(
        model_name="ms-marco-MultiBERT-L-12",
        cache_dir="/cache/flashrank",
    )
    assert reranker.is_enabled is True
    assert reranker.cache_dir == "/cache/flashrank"
    candidates = _make_candidates(3)
    top = await reranker.rerank(query="retention policy", candidates=candidates, top_k=2)
    assert FakeRanker.seen_kwargs == {
        "model_name": "ms-marco-MultiBERT-L-12",
        "cache_dir": "/cache/flashrank",
    }
    assert [c.chunk_index for c in top] == [2, 0]
    assert top[0].score == pytest.approx(0.95)
    assert top[1].score == pytest.approx(0.7)
    await reranker.health_check()


@pytest.mark.asyncio
async def test_flashrank_reranker_falls_back_cleanly_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "flashrank", None)
    reranker = FlashRankReranker(fallback_to_noop=True)
    candidates = _make_candidates(3)
    top = await reranker.rerank(query="q", candidates=candidates, top_k=2)
    assert [c.chunk_index for c in top] == [0, 1]


@pytest.mark.asyncio
async def test_http_reranker_supports_infinity_and_tei_formats() -> None:
    async def infinity_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        body = json.loads(request.content.decode("utf-8"))
        assert body["query"] == "privacy"
        assert len(body["documents"]) == 3
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 2, "relevance_score": 0.91},
                    {"index": 0, "relevance_score": 0.44},
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(infinity_handler))
    reranker = HttpRerankerProvider(
        base_url="http://infinity:7997",
        model="BAAI/bge-reranker-v2-m3",
        api_key="secret",
        client=client,
    )
    top = await reranker.rerank(query="privacy", candidates=_make_candidates(3), top_k=2)
    assert [c.chunk_index for c in top] == [2, 0]
    assert top[0].score == pytest.approx(0.91)
    await reranker.health_check()
    await client.aclose()

    # TEI list response format
    async def tei_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {"index": 1, "score": 0.88},
                {"index": 2, "score": 0.55},
            ],
        )

    tei_client = httpx.AsyncClient(transport=httpx.MockTransport(tei_handler))
    tei_reranker = HttpRerankerProvider(base_url="http://tei:8080", client=tei_client)
    top_tei = await tei_reranker.rerank(query="privacy", candidates=_make_candidates(3), top_k=2)
    assert [c.chunk_index for c in top_tei] == [1, 2]
    await tei_client.aclose()


@pytest.mark.asyncio
async def test_http_reranker_raises_model_unavailable_on_error() -> None:
    async def fail_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="overloaded")

    client = httpx.AsyncClient(transport=httpx.MockTransport(fail_handler))
    reranker = HttpRerankerProvider(base_url="http://infinity:7997", client=client)
    with pytest.raises(ModelUnavailableError):
        await reranker.rerank(query="test", candidates=_make_candidates(2), top_k=2)
    with pytest.raises(ModelUnavailableError):
        await reranker.health_check()
    await client.aclose()
