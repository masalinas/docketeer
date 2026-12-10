"""Unit tests for EmbedJobProcessor lifecycle, batching, idempotency, retries, and DLQ."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest

from app.adapters.qdrant_store import QdrantVectorStore
from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.core import constants
from app.core.exceptions import EmbeddingFailedError, EmbeddingTransientError
from app.db.models import Base
from app.db.repositories import CollectionRepository, DocumentRepository
from app.db.session import create_engine_and_sessionmaker
from app.models.common import DocumentStatus, ErrorCode
from app.ports.embeddings import SparseVector
from app.ports.parser import ParsedChunk
from app.workers.base import StreamMessage, StreamWorker, StreamWorkerConfig
from app.workers.embed_processor import EmbedJobProcessor
from tests.conftest import InMemoryBlobStore
from tests.test_qdrant_store import FakeAsyncQdrantClient


@dataclass
class _StubEmbeddingProvider:
    dim: int = 4
    fail_permanent: bool = False
    fail_transient: bool = False
    calls: int = 0
    seen_batches: list[list[str]] = field(default_factory=list)

    @property
    def model_name(self) -> str:
        return "nomic-embed-text"

    @property
    def dimension(self) -> int:
        return self.dim

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.seen_batches.append(list(texts))
        if self.fail_permanent:
            raise EmbeddingFailedError("Embedding dimension mismatch: expected 4, got 3")
        if self.fail_transient:
            raise EmbeddingTransientError("HTTP 429 rate limit exceeded")
        return [[float(idx + 1), 0.5, 0.25, 0.1] for idx, _ in enumerate(texts)]

    async def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.5, 0.25, 0.1]

    async def health_check(self) -> None:
        if self.fail_transient:
            raise EmbeddingTransientError("Unreachable")


async def _setup_embed_worker(
    embedder: _StubEmbeddingProvider,
    *,
    batch_size: int = 2,
    max_attempts: int = 3,
) -> tuple[
    Any,
    Any,
    Any,
    InMemoryBlobStore,
    RedisStreamQueue,
    FakeAsyncQdrantClient,
    QdrantVectorStore,
    EmbedJobProcessor,
    StreamWorker,
]:
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        await CollectionRepository(session).ensure_default()

    redis = fakeredis.aioredis.FakeRedis()
    blob_store = InMemoryBlobStore()
    queue = RedisStreamQueue(redis)
    event_bus = RedisEventBus(redis, history_maxlen=100)
    fake_qdrant = FakeAsyncQdrantClient()
    vector_store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name=embedder.model_name,
        dimension=embedder.dimension,
        client=fake_qdrant,
    )
    sparse_encoder = FastEmbedSparseEncoder(mode="hash_bm25")

    processor = EmbedJobProcessor(
        redis=redis,
        session_factory=factory,
        blob_store=blob_store,
        event_bus=event_bus,
        embedding_provider=embedder,
        sparse_encoder=sparse_encoder,
        vector_store=vector_store,
        batch_size=batch_size,
        max_attempts=max_attempts,
    )
    worker = StreamWorker(
        redis=redis,
        config=StreamWorkerConfig(
            stream_name=constants.STREAM_EMBED,
            dead_letter_stream=constants.STREAM_EMBED_DEAD,
            group_name=constants.GROUP_EMBED_WORKERS,
            lock_prefix=constants.LOCK_PREFIX_EMBED,
            concurrency=1,
            batch_size=4,
            block_ms=50,
            max_attempts=max_attempts,
        ),
        handler=processor.process,
        consumer_name="test-embed-1",
    )
    await worker.ensure_group()
    return (
        engine,
        factory,
        redis,
        blob_store,
        queue,
        fake_qdrant,
        vector_store,
        processor,
        worker,
    )


def _build_chunks_jsonl(doc_id: UUID, count: int, collection_id: str = "default") -> bytes:
    chunks = [
        ParsedChunk(
            chunk_index=i,
            document_id=doc_id,
            collection_id=collection_id,
            filename="policy.md",
            page_number=1,
            section=f"Clause {i + 1}",
            text=f"Policy clause {i + 1} governing private RAG indexing.",
            contextualized_text=f"policy.md | Clause {i + 1}\nPolicy clause {i + 1} governing private RAG indexing.",
            token_count=10,
            char_count=52,
        )
        for i in range(count)
    ]
    return ("\n".join(c.model_dump_json() for c in chunks) + "\n").encode("utf-8")


@pytest.mark.asyncio
async def test_embed_worker_happy_path_indexes_qdrant_updates_db_and_emits_sse() -> None:
    embedder = _StubEmbeddingProvider(dim=4)
    (
        engine,
        factory,
        redis,
        blob_store,
        queue,
        fake_qdrant,
        vector_store,
        _processor,
        worker,
    ) = await _setup_embed_worker(embedder, batch_size=2)

    try:
        doc_id = uuid4()
        chunks_key = constants.parsed_chunks_key(str(doc_id))
        await blob_store.put_object(
            chunks_key, _build_chunks_jsonl(doc_id, 5), "application/x-ndjson"
        )

        async with factory() as session:
            repo = DocumentRepository(session)
            await repo.create(
                document_id=doc_id,
                collection_id="default",
                filename="policy.md",
                content_type="text/markdown",
                file_size_bytes=512,
                sha256="a" * 64,
                s3_key=constants.raw_s3_key("default", str(doc_id), "policy.md"),
            )
            await repo.update_status(
                doc_id, status=DocumentStatus.embedding, progress=0.0, chunk_count=5
            )

        await queue.enqueue_embed_job(
            document_id=doc_id,
            collection_id="default",
            chunks_s3_key=chunks_key,
            chunk_count=5,
            filename="policy.md",
        )

        dispatched = await worker.read_once()
        assert dispatched == 1
        await worker.wait_in_flight()

        # Verify 3 micro-batches (2 + 2 + 1)
        assert embedder.calls == 3
        assert [len(b) for b in embedder.seen_batches] == [2, 2, 1]

        # Verify Qdrant hybrid points
        stored = list(fake_qdrant.points[vector_store.physical_collection_name].values())
        assert len(stored) == 5
        for pt in stored:
            assert pt.payload is not None
            assert pt.payload["document_id"] == str(doc_id)
            assert pt.payload["collection_id"] == "default"
            assert isinstance(pt.vector, dict)
            assert "dense" in pt.vector
            assert "sparse" in pt.vector

        # Verify DB status == ready, progress == 100.0, completed_at populated
        async with factory() as session:
            updated = await DocumentRepository(session).get_by_id(doc_id)
            assert updated is not None
            assert updated.status == DocumentStatus.ready.value
            assert updated.progress == 100.0
            assert updated.chunk_count == 5
            assert updated.completed_at is not None

        # Verify SSE history contains progress updates + indexing + ready status transitions
        history = await redis.xrange(constants.STREAM_EVENTS_HISTORY)
        events = [(e[1][b"event"].decode(), json.loads(e[1][b"payload"])) for e in history]
        progress_events = [d for ev, d in events if ev == "document.progress"]
        status_events = [d["status"] for ev, d in events if ev == "document.status_changed"]
        assert len(progress_events) == 3
        assert [p["processed_units"] for p in progress_events] == [2, 4, 5]
        assert status_events == ["indexing", "ready"]

        # Verify message XACKed (PEL empty)
        pending = await redis.xpending(constants.STREAM_EMBED, constants.GROUP_EMBED_WORKERS)
        assert pending["pending"] == 0
    finally:
        await redis.aclose()
        await engine.dispose()


@pytest.mark.asyncio
async def test_embed_worker_idempotent_skip_for_already_ready_and_deleted_docs() -> None:
    embedder = _StubEmbeddingProvider(dim=4)
    (
        engine,
        factory,
        redis,
        _blob_store,
        queue,
        _fake_qdrant,
        _vector_store,
        _processor,
        worker,
    ) = await _setup_embed_worker(embedder)

    try:
        ready_doc_id = uuid4()
        deleted_doc_id = uuid4()

        async with factory() as session:
            repo = DocumentRepository(session)
            await repo.create(
                document_id=ready_doc_id,
                collection_id="default",
                filename="done.md",
                content_type="text/markdown",
                file_size_bytes=128,
                sha256="b" * 64,
                s3_key=constants.raw_s3_key("default", str(ready_doc_id), "done.md"),
            )
            await repo.update_status(ready_doc_id, status=DocumentStatus.ready, progress=100.0)

        await queue.enqueue_embed_job(
            document_id=ready_doc_id,
            collection_id="default",
            chunks_s3_key=constants.parsed_chunks_key(str(ready_doc_id)),
            chunk_count=2,
            filename="done.md",
        )
        await queue.enqueue_embed_job(
            document_id=deleted_doc_id,
            collection_id="default",
            chunks_s3_key=constants.parsed_chunks_key(str(deleted_doc_id)),
            chunk_count=2,
            filename="gone.md",
        )

        dispatched = await worker.read_once()
        assert dispatched == 2
        await worker.wait_in_flight()

        assert embedder.calls == 0
        pending = await redis.xpending(constants.STREAM_EMBED, constants.GROUP_EMBED_WORKERS)
        assert pending["pending"] == 0
    finally:
        await redis.aclose()
        await engine.dispose()


@pytest.mark.asyncio
async def test_embed_worker_missing_chunks_or_permanent_error_routes_to_dlq_immediately() -> None:
    embedder = _StubEmbeddingProvider(dim=4, fail_permanent=True)
    (
        engine,
        factory,
        redis,
        blob_store,
        queue,
        _fake_qdrant,
        _vector_store,
        _processor,
        worker,
    ) = await _setup_embed_worker(embedder, max_attempts=3)

    try:
        missing_doc_id = uuid4()
        bad_dim_doc_id = uuid4()

        await blob_store.put_object(
            constants.parsed_chunks_key(str(bad_dim_doc_id)),
            _build_chunks_jsonl(bad_dim_doc_id, 1),
            "application/x-ndjson",
        )

        async with factory() as session:
            repo = DocumentRepository(session)
            for did, h in [(missing_doc_id, "c" * 64), (bad_dim_doc_id, "d" * 64)]:
                await repo.create(
                    document_id=did,
                    collection_id="default",
                    filename="doc.md",
                    content_type="text/markdown",
                    file_size_bytes=64,
                    sha256=h,
                    s3_key=constants.raw_s3_key("default", str(did), "doc.md"),
                )
                await repo.update_status(did, status=DocumentStatus.embedding)

        for did in (missing_doc_id, bad_dim_doc_id):
            await queue.enqueue_embed_job(
                document_id=did,
                collection_id="default",
                chunks_s3_key=constants.parsed_chunks_key(str(did)),
                chunk_count=1,
                filename="doc.md",
            )

        await worker.read_once()
        await worker.wait_in_flight()

        async with factory() as session:
            repo = DocumentRepository(session)
            d1 = await repo.get_by_id(missing_doc_id)
            d2 = await repo.get_by_id(bad_dim_doc_id)
            assert d1 is not None and d1.status == DocumentStatus.failed.value
            assert (
                d1.error_json is not None
                and d1.error_json["code"] == ErrorCode.DOCUMENT_NOT_FOUND.value
            )
            assert d2 is not None and d2.status == DocumentStatus.failed.value
            assert (
                d2.error_json is not None
                and d2.error_json["code"] == ErrorCode.EMBEDDING_FAILED.value
            )

        dlq_entries = await redis.xrange(constants.STREAM_EMBED_DEAD)
        assert len(dlq_entries) == 2
        pending = await redis.xpending(constants.STREAM_EMBED, constants.GROUP_EMBED_WORKERS)
        assert pending["pending"] == 0
    finally:
        await redis.aclose()
        await engine.dispose()


@pytest.mark.asyncio
async def test_embed_worker_transient_retries_then_dlq_on_max_attempts() -> None:
    embedder = _StubEmbeddingProvider(dim=4, fail_transient=True)
    (
        engine,
        factory,
        redis,
        blob_store,
        queue,
        _fake_qdrant,
        _vector_store,
        processor,
        worker,
    ) = await _setup_embed_worker(embedder, max_attempts=3)

    try:
        doc_id = uuid4()
        chunks_key = constants.parsed_chunks_key(str(doc_id))
        await blob_store.put_object(
            chunks_key, _build_chunks_jsonl(doc_id, 1), "application/x-ndjson"
        )
        async with factory() as session:
            repo = DocumentRepository(session)
            await repo.create(
                document_id=doc_id,
                collection_id="default",
                filename="retry.md",
                content_type="text/markdown",
                file_size_bytes=64,
                sha256="e" * 64,
                s3_key=constants.raw_s3_key("default", str(doc_id), "retry.md"),
            )
            await repo.update_status(doc_id, status=DocumentStatus.embedding)

        msg_id = await queue.enqueue_embed_job(
            document_id=doc_id,
            collection_id="default",
            chunks_s3_key=chunks_key,
            chunk_count=1,
            filename="retry.md",
        )

        # Attempt 1 via worker: leaves unacked
        await worker.read_once()
        await worker.wait_in_flight()
        pending = await redis.xpending(constants.STREAM_EMBED, constants.GROUP_EMBED_WORKERS)
        assert pending["pending"] == 1
        assert await redis.xlen(constants.STREAM_EMBED_DEAD) == 0

        # Attempt 2: still leaves unacked
        await processor.process(
            StreamMessage(
                msg_id=msg_id,
                fields={
                    "document_id": str(doc_id),
                    "collection_id": "default",
                    "chunks_s3_key": chunks_key,
                },
                delivery_count=2,
                consumer_name="test-embed-1",
            )
        )
        assert await redis.xlen(constants.STREAM_EMBED_DEAD) == 0

        # Attempt 3 (== max_attempts): marks failed, writes DLQ, XACKs
        await processor.process(
            StreamMessage(
                msg_id=msg_id,
                fields={
                    "document_id": str(doc_id),
                    "collection_id": "default",
                    "chunks_s3_key": chunks_key,
                },
                delivery_count=3,
                consumer_name="test-embed-1",
            )
        )
        assert await redis.xlen(constants.STREAM_EMBED_DEAD) == 1
        pending = await redis.xpending(constants.STREAM_EMBED, constants.GROUP_EMBED_WORKERS)
        assert pending["pending"] == 0

        async with factory() as session:
            doc = await DocumentRepository(session).get_by_id(doc_id)
            assert doc is not None and doc.status == DocumentStatus.failed.value
    finally:
        await redis.aclose()
        await engine.dispose()


@pytest.mark.asyncio
async def test_embed_worker_poison_pill_exceeding_max_attempts_routes_to_dlq_without_embedding() -> (
    None
):
    embedder = _StubEmbeddingProvider(dim=4)
    (
        engine,
        factory,
        redis,
        blob_store,
        queue,
        _fake_qdrant,
        _vector_store,
        processor,
        _worker,
    ) = await _setup_embed_worker(embedder, max_attempts=3)

    try:
        doc_id = uuid4()
        chunks_key = constants.parsed_chunks_key(str(doc_id))
        await blob_store.put_object(
            chunks_key, _build_chunks_jsonl(doc_id, 1), "application/x-ndjson"
        )
        async with factory() as session:
            repo = DocumentRepository(session)
            await repo.create(
                document_id=doc_id,
                collection_id="default",
                filename="poison.md",
                content_type="text/markdown",
                file_size_bytes=64,
                sha256="f" * 64,
                s3_key=constants.raw_s3_key("default", str(doc_id), "poison.md"),
            )
            await repo.update_status(doc_id, status=DocumentStatus.embedding)

        msg_id = await queue.enqueue_embed_job(
            document_id=doc_id,
            collection_id="default",
            chunks_s3_key=chunks_key,
            chunk_count=1,
            filename="poison.md",
        )
        # Deliver directly with delivery_count = 4 (> max_attempts = 3)
        await processor.process(
            StreamMessage(
                msg_id=msg_id,
                fields={
                    "document_id": str(doc_id),
                    "collection_id": "default",
                    "chunks_s3_key": chunks_key,
                },
                delivery_count=4,
                consumer_name="test-embed-1",
            )
        )

        assert embedder.calls == 0
        assert await redis.xlen(constants.STREAM_EMBED_DEAD) == 1
        async with factory() as session:
            doc = await DocumentRepository(session).get_by_id(doc_id)
            assert doc is not None and doc.status == DocumentStatus.failed.value
    finally:
        await redis.aclose()
        await engine.dispose()


@pytest.mark.asyncio
async def test_embed_worker_prefixes_section_heading_in_sparse_texts() -> None:
    @dataclass
    class _SpySparseEncoder:
        seen_texts: list[str] = field(default_factory=list)

        async def encode_documents(self, texts: list[str]) -> list[SparseVector]:
            self.seen_texts.extend(texts)
            return [SparseVector(indices=[idx + 1], values=[1.0]) for idx in range(len(texts))]

        async def encode_query(self, text: str) -> SparseVector:
            return SparseVector(indices=[1], values=[1.0])

    embedder = _StubEmbeddingProvider(dim=4)
    (
        engine,
        factory,
        redis,
        blob_store,
        queue,
        _fake_qdrant,
        _vector_store,
        processor,
        worker,
    ) = await _setup_embed_worker(embedder, batch_size=4)
    spy_sparse = _SpySparseEncoder()
    processor.sparse_encoder = spy_sparse

    try:
        doc_id = uuid4()
        chunks_key = constants.parsed_chunks_key(str(doc_id))
        chunks = [
            ParsedChunk(
                chunk_index=0,
                document_id=doc_id,
                collection_id="default",
                filename="paper.pdf",
                page_number=3,
                section="2.2 Preprocessing, Windowing, and Feature Extraction",
                text="Continuous 6-channel inertial streams were segmented into windows.",
                contextualized_text=(
                    "paper.pdf\n2.2 Preprocessing, Windowing, and Feature Extraction\n"
                    "Continuous 6-channel inertial streams were segmented into windows."
                ),
                token_count=20,
                char_count=66,
            ),
            ParsedChunk(
                chunk_index=1,
                document_id=doc_id,
                collection_id="default",
                filename="paper.pdf",
                page_number=1,
                section=None,
                text="Unheaded preamble paragraph.",
                contextualized_text="paper.pdf\nUnheaded preamble paragraph.",
                token_count=8,
                char_count=28,
            ),
        ]
        raw_jsonl = ("\n".join(c.model_dump_json() for c in chunks) + "\n").encode("utf-8")
        await blob_store.put_object(chunks_key, raw_jsonl, "application/x-ndjson")

        async with factory() as session:
            repo = DocumentRepository(session)
            await repo.create(
                document_id=doc_id,
                collection_id="default",
                filename="paper.pdf",
                content_type="application/pdf",
                file_size_bytes=1024,
                sha256="9" * 64,
                s3_key=constants.raw_s3_key("default", str(doc_id), "paper.pdf"),
            )
            await repo.update_status(
                doc_id, status=DocumentStatus.embedding, progress=0.0, chunk_count=2
            )

        await queue.enqueue_embed_job(
            document_id=doc_id,
            collection_id="default",
            chunks_s3_key=chunks_key,
            chunk_count=2,
            filename="paper.pdf",
        )

        dispatched = await worker.read_once()
        assert dispatched == 1
        await worker.wait_in_flight()

        assert spy_sparse.seen_texts == [
            (
                "2.2 Preprocessing, Windowing, and Feature Extraction\n"
                "Continuous 6-channel inertial streams were segmented into windows."
            ),
            "Unheaded preamble paragraph.",
        ]
    finally:
        await redis.aclose()
        await engine.dispose()
