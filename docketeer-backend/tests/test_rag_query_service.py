"""Unit tests for RagQueryService orchestration, prompting, fallback, and SSE streaming."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.adapters.rerankers import NoopReranker
from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.core.config import Settings
from app.core.exceptions import (
    CollectionNotFoundError,
    ModelUnavailableError,
    VectorStoreUnavailableError,
)
from app.db.models import Base
from app.db.repositories import CollectionRepository
from app.db.session import create_engine_and_sessionmaker
from app.models.query import QueryHistoryMessage, QueryRequest
from app.ports.embeddings import SparseVector
from app.ports.llm import ChatMessage, LLMResult, LLMStreamChunk
from app.ports.vector_store import ChunkPoint, RetrievedChunk
from app.services.rag_query import NO_RESULTS_ANSWER, RagQueryService


@dataclass
class _FakeEmbedder:
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]

    async def health_check(self) -> None:
        return None

    @property
    def model_name(self) -> str:
        return "nomic-embed-text"

    @property
    def dimension(self) -> int:
        return 4


@dataclass
class _FakeVectorStore:
    chunks: list[RetrievedChunk] = field(default_factory=list)
    fail_search: bool = False
    last_limit: int | None = None

    @property
    def active_collection_name(self) -> str:
        return "chunks_active"

    @property
    def physical_collection_name(self) -> str:
        return "chunks_nomic_embed_text_4"

    async def ensure_collection(self, dimension: int) -> None:
        return None

    async def upsert_document_chunks(
        self, *, document_id: UUID, points: list[ChunkPoint], ingestion_version: str
    ) -> int:
        return len(points)

    async def delete_document_vectors(self, document_id: UUID) -> None:
        return None

    async def hybrid_search(
        self,
        *,
        dense_vector: list[float],
        sparse_vector: SparseVector,
        collection_id: str,
        document_ids: list[UUID] | None = None,
        limit: int = 24,
    ) -> list[RetrievedChunk]:
        self.last_limit = limit
        if self.fail_search:
            raise VectorStoreUnavailableError("Qdrant down")
        return [
            c
            for c in self.chunks
            if c.collection_id == collection_id
            and (not document_ids or c.document_id in document_ids)
        ][:limit]

    async def health_check(self) -> None:
        return None


@dataclass
class _FailingReranker:
    @property
    def is_enabled(self) -> bool:
        return True

    async def rerank(
        self, *, query: str, candidates: list[RetrievedChunk], top_k: int
    ) -> list[RetrievedChunk]:
        raise ModelUnavailableError("reranker timed out")

    async def health_check(self) -> None:
        raise ModelUnavailableError("reranker down")


@dataclass
class _FakeLLM:
    answer: str = "Notice period is 30 days [1]."
    tokens: list[str] = field(default_factory=lambda: ["Notice ", "period ", "is 30 days [1]."])
    fail_mid_stream: bool = False
    seen_messages: list[ChatMessage] = field(default_factory=list)

    @property
    def model_name(self) -> str:
        return "qwen2.5:3b"

    async def generate(
        self, messages: list[ChatMessage], *, temperature: float = 0.1, max_tokens: int = 1024
    ) -> LLMResult:
        self.seen_messages = list(messages)
        return LLMResult(
            text=self.answer,
            model=self.model_name,
            finish_reason="stop",
            prompt_tokens=80,
            completion_tokens=10,
            total_tokens=90,
        )

    async def stream(
        self, messages: list[ChatMessage], *, temperature: float = 0.1, max_tokens: int = 1024
    ) -> AsyncIterator[LLMStreamChunk]:
        self.seen_messages = list(messages)
        for idx, tok in enumerate(self.tokens):
            if self.fail_mid_stream and idx == 1:
                raise ModelUnavailableError("Upstream Ollama crashed mid-stream")
            yield LLMStreamChunk(delta=tok)
        yield LLMStreamChunk(
            finish_reason="stop", prompt_tokens=80, completion_tokens=10, total_tokens=90
        )

    async def health_check(self) -> None:
        return None


async def _make_session_factory() -> tuple[Any, Any]:
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        await CollectionRepository(session).ensure_default()
    return engine, factory


@pytest.mark.asyncio
async def test_rag_query_sync_includes_history_citations_and_reranker_fallback() -> None:
    engine, factory = await _make_session_factory()
    try:
        doc_id = uuid4()
        chunks = [
            RetrievedChunk(
                document_id=doc_id,
                collection_id="default",
                chunk_index=0,
                filename="msa.pdf",
                page_number=3,
                section="Termination",
                text="Either party may terminate with 30 days written notice.",
                contextualized_text="Termination\nEither party may terminate with 30 days written notice.",
                score=0.92,
            )
        ]
        llm = _FakeLLM()
        vs = _FakeVectorStore(chunks=chunks)
        svc = RagQueryService(
            settings=Settings(rag_retrieval_oversample_factor=4, reranker_fallback_on_error=True),
            vector_store=vs,
            embedding_provider=_FakeEmbedder(),
            sparse_encoder=FastEmbedSparseEncoder(mode="hash_bm25"),
            reranker=_FailingReranker(),  # falls back gracefully to RRF
            llm_provider=llm,
        )

        payload = QueryRequest(
            query="How many days notice is required?",
            collection_id="default",
            top_k=3,
            stream=False,
            history=[
                QueryHistoryMessage(role="user", content="We are reviewing the MSA."),
                QueryHistoryMessage(
                    role="assistant", content="Sure, what would you like to check?"
                ),
            ],
        )
        async with factory() as session:
            resp = await svc.execute_sync(session, payload)

        assert vs.last_limit == 12  # top_k * oversample_factor
        assert resp.answer == "Notice period is 30 days [1]."
        assert resp.model == "qwen2.5:3b"
        assert resp.usage.total_tokens == 90
        assert len(resp.sources) == 1
        assert resp.sources[0].filename == "msa.pdf"
        assert resp.sources[0].page_number == 3
        # System + 2 history turns + final context/question turn
        assert [m.role for m in llm.seen_messages] == ["system", "user", "assistant", "user"]
        assert "[1] (msa.pdf, p.3, Termination)" in llm.seen_messages[-1].content
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rag_query_unknown_collection_and_zero_hits_safe_fallback() -> None:
    engine, factory = await _make_session_factory()
    try:
        llm = _FakeLLM()
        svc = RagQueryService(
            settings=Settings(),
            vector_store=_FakeVectorStore(chunks=[]),
            embedding_provider=_FakeEmbedder(),
            sparse_encoder=FastEmbedSparseEncoder(mode="hash_bm25"),
            reranker=NoopReranker(),
            llm_provider=llm,
        )

        async with factory() as session:
            with pytest.raises(CollectionNotFoundError):
                await svc.execute_sync(
                    session,
                    QueryRequest(query="hi", collection_id="nonexistent", stream=False),
                )

            resp = await svc.execute_sync(
                session,
                QueryRequest(query="unmatched topic", collection_id="default", stream=False),
            )
            assert resp.sources == []
            assert resp.answer == NO_RESULTS_ANSWER
            assert llm.seen_messages == []  # LLM was never called on zero hits
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rag_query_stream_happy_path_and_mid_stream_error() -> None:
    engine, factory = await _make_session_factory()
    try:
        chunk = RetrievedChunk(
            document_id=uuid4(),
            collection_id="default",
            chunk_index=0,
            filename="guide.md",
            page_number=1,
            section="Intro",
            text="Docketeer runs privately.",
            contextualized_text="Intro\nDocketeer runs privately.",
            score=0.88,
        )
        req = QueryRequest(query="Does it run privately?", collection_id="default", stream=True)

        # Happy path stream
        svc_ok = RagQueryService(
            settings=Settings(),
            vector_store=_FakeVectorStore(chunks=[chunk]),
            embedding_provider=_FakeEmbedder(),
            sparse_encoder=FastEmbedSparseEncoder(mode="hash_bm25"),
            reranker=NoopReranker(),
            llm_provider=_FakeLLM(tokens=["Yes, ", "privately [1]."]),
        )
        async with factory() as session:
            prepared = await svc_ok.prepare_query(session, req)
        events = [ev async for ev in svc_ok.stream_events(prepared)]
        assert [e["event"] for e in events] == ["sources", "token", "token", "done"]
        assert json.loads(events[0]["data"])["sources"][0]["filename"] == "guide.md"
        assert json.loads(events[1]["data"]) == {"event": "token", "delta": "Yes, ", "index": 0}
        assert json.loads(events[2]["data"]) == {
            "event": "token",
            "delta": "privately [1].",
            "index": 1,
        }
        assert json.loads(events[3]["data"])["finish_reason"] == "stop"

        # Mid-stream failure emits terminal error event
        svc_err = RagQueryService(
            settings=Settings(),
            vector_store=_FakeVectorStore(chunks=[chunk]),
            embedding_provider=_FakeEmbedder(),
            sparse_encoder=FastEmbedSparseEncoder(mode="hash_bm25"),
            reranker=NoopReranker(),
            llm_provider=_FakeLLM(tokens=["Part 1", "Part 2"], fail_mid_stream=True),
        )
        async with factory() as session:
            prepared_err = await svc_err.prepare_query(session, req)
        err_events = [ev async for ev in svc_err.stream_events(prepared_err)]
        assert [e["event"] for e in err_events] == ["sources", "token", "error"]
        err_body = json.loads(err_events[-1]["data"])
        assert err_body["error"]["code"] == "MODEL_UNAVAILABLE"
    finally:
        await engine.dispose()
