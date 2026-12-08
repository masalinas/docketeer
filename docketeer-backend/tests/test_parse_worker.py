"""Unit tests for ParseJobProcessor lifecycle, S3 artifacts, idempotency, retries, and DLQ."""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID, uuid4

import fakeredis.aioredis

from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.core import constants
from app.core.exceptions import ParserFailedError, ParserTransientError
from app.db.models import Base
from app.db.repositories import CollectionRepository, DocumentRepository
from app.db.session import create_engine_and_sessionmaker
from app.models.common import DocumentStatus
from app.ports.parser import ParsedChunk, ParseResult, ProgressCallback
from app.workers.base import StreamMessage, StreamWorker, StreamWorkerConfig
from app.workers.parse_processor import ParseJobProcessor
from tests.conftest import InMemoryBlobStore


@dataclass
class _StubParser:
    fail_permanent: bool = False
    fail_transient: bool = False
    calls: int = 0

    async def parse_and_chunk(
        self,
        data: bytes,
        *,
        filename: str,
        content_type: str,
        document_id: UUID,
        collection_id: str,
        on_progress: ProgressCallback | None = None,
    ) -> ParseResult:
        self.calls += 1
        if on_progress is not None:
            await on_progress(1, 2)
        if self.fail_permanent:
            raise ParserFailedError("Corrupt stream in test document")
        if self.fail_transient:
            raise ParserTransientError("Temporary storage timeout")
        chunks = [
            ParsedChunk(
                chunk_index=0,
                document_id=document_id,
                collection_id=collection_id,
                filename=filename,
                page_number=1,
                section="Intro",
                text="First chunk content.",
                contextualized_text=f"{filename} | Intro\nFirst chunk content.",
                token_count=10,
                char_count=20,
            ),
            ParsedChunk(
                chunk_index=1,
                document_id=document_id,
                collection_id=collection_id,
                filename=filename,
                page_number=2,
                section="Details",
                text="Second chunk content.",
                contextualized_text=f"{filename} | Details\nSecond chunk content.",
                token_count=12,
                char_count=21,
            ),
        ]
        return ParseResult(
            page_count=2,
            markdown="# Intro\n\nFirst chunk content.\n\n# Details\n\nSecond chunk content.",
            document_json={"pages": 2, "filename": filename},
            chunks=chunks,
            ocr_pages=0,
            parser_engine="stub",
        )


async def _setup_worker(parser: _StubParser, max_attempts: int = 3):
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        await CollectionRepository(session).ensure_default()

    redis = fakeredis.aioredis.FakeRedis()
    blob_store = InMemoryBlobStore()
    queue = RedisStreamQueue(redis)
    event_bus = RedisEventBus(redis, history_maxlen=100)
    processor = ParseJobProcessor(
        redis=redis,
        session_factory=factory,
        blob_store=blob_store,
        queue=queue,
        event_bus=event_bus,
        parser=parser,
        max_attempts=max_attempts,
    )
    worker = StreamWorker(
        redis=redis,
        config=StreamWorkerConfig(
            stream_name=constants.STREAM_PARSE,
            dead_letter_stream=constants.STREAM_PARSE_DEAD,
            group_name=constants.GROUP_PARSE_WORKERS,
            lock_prefix=constants.LOCK_PREFIX_PARSE,
            concurrency=1,
            batch_size=4,
            block_ms=50,
            max_attempts=max_attempts,
        ),
        handler=processor.process,
        consumer_name="test-parse-1",
    )
    await worker.ensure_group()
    return engine, factory, redis, blob_store, queue, processor, worker


async def test_parse_happy_path_persists_s3_updates_db_enqueues_embed_and_emits_sse() -> None:
    parser = _StubParser()
    engine, factory, redis, blob_store, queue, _, worker = await _setup_worker(parser)
    try:
        doc_id = uuid4()
        s3_key = constants.raw_s3_key("default", str(doc_id), "msa.pdf")
        await blob_store.put_object(s3_key, b"%PDF-1.4 dummy", "application/pdf")
        async with factory() as session:
            await DocumentRepository(session).create(
                document_id=doc_id,
                collection_id="default",
                filename="msa.pdf",
                content_type="application/pdf",
                file_size_bytes=14,
                sha256="a" * 64,
                s3_key=s3_key,
            )
        await queue.enqueue_parse_job(
            document_id=doc_id,
            collection_id="default",
            s3_key=s3_key,
            filename="msa.pdf",
            content_type="application/pdf",
            sha256="a" * 64,
        )

        await worker.read_once()
        await worker.wait_in_flight()

        # Verify S3 artifacts
        doc_id_str = str(doc_id)
        md_raw = await blob_store.get_object(constants.parsed_md_key(doc_id_str))
        json_raw = await blob_store.get_object(constants.parsed_json_key(doc_id_str))
        chunks_raw = await blob_store.get_object(constants.parsed_chunks_key(doc_id_str))
        assert md_raw is not None and b"First chunk content" in md_raw
        assert json_raw is not None and json.loads(json_raw)["pages"] == 2
        assert chunks_raw is not None
        lines = [json.loads(line) for line in chunks_raw.decode().splitlines() if line.strip()]
        assert len(lines) == 2 and lines[0]["chunk_index"] == 0 and lines[1]["chunk_index"] == 1

        # Verify DB status & counts
        async with factory() as session:
            doc = await DocumentRepository(session).get_by_id(doc_id)
            assert doc is not None
            assert doc.status == DocumentStatus.embedding.value
            assert doc.page_count == 2
            assert doc.chunk_count == 2

        # Verify stream:embed hand-off and stream:parse PEL is empty (XACKed)
        embed_entries = await redis.xrange(constants.STREAM_EMBED, min="-", max="+")
        assert len(embed_entries) == 1
        assert embed_entries[0][1][b"chunk_count"].decode() == "2"
        pending = await redis.xpending(constants.STREAM_PARSE, constants.GROUP_PARSE_WORKERS)
        assert pending["pending"] == 0

        # Verify SSE history captured parsing -> chunking -> embedding
        history = await redis.xrange(constants.STREAM_EVENTS_HISTORY, min="-", max="+")
        statuses = [
            json.loads(f[b"payload"].decode())["status"]
            for _, f in history
            if f[b"event"].decode() == "document.status_changed"
        ]
        assert statuses == ["parsing", "chunking", "embedding"]
    finally:
        await redis.aclose()
        await engine.dispose()


async def test_parse_idempotency_and_deleted_document() -> None:
    parser = _StubParser()
    engine, factory, redis, _, queue, _, worker = await _setup_worker(parser)
    try:
        # 1. Deleted document message -> ACKed cleanly
        deleted_id = uuid4()
        await queue.enqueue_parse_job(
            document_id=deleted_id,
            collection_id="default",
            s3_key="raw/default/deleted/a.pdf",
            filename="a.pdf",
            content_type="application/pdf",
            sha256="b" * 64,
        )
        # 2. Already in embedding status -> idempotent ACK without invoking parser
        existing_id = uuid4()
        async with factory() as session:
            await DocumentRepository(session).create(
                document_id=existing_id,
                collection_id="default",
                filename="done.pdf",
                content_type="application/pdf",
                file_size_bytes=10,
                sha256="c" * 64,
                s3_key="raw/default/done/done.pdf",
                status=DocumentStatus.embedding,
            )
        await queue.enqueue_parse_job(
            document_id=existing_id,
            collection_id="default",
            s3_key="raw/default/done/done.pdf",
            filename="done.pdf",
            content_type="application/pdf",
            sha256="c" * 64,
        )

        await worker.read_once()
        await worker.wait_in_flight()

        assert parser.calls == 0
        assert len(await redis.xrange(constants.STREAM_EMBED, min="-", max="+")) == 0
        assert len(await redis.xrange(constants.STREAM_PARSE_DEAD, min="-", max="+")) == 0
        pending = await redis.xpending(constants.STREAM_PARSE, constants.GROUP_PARSE_WORKERS)
        assert pending["pending"] == 0
    finally:
        await redis.aclose()
        await engine.dispose()


async def test_permanent_failure_and_transient_retry_exhaustion_dlq() -> None:
    # Part A: Permanent ParserFailedError -> immediate DLQ + failed status on attempt 1
    perm_parser = _StubParser(fail_permanent=True)
    engine, factory, redis, blob_store, queue, processor, worker = await _setup_worker(
        perm_parser, max_attempts=2
    )
    try:
        doc1 = uuid4()
        key1 = constants.raw_s3_key("default", str(doc1), "corrupt.pdf")
        await blob_store.put_object(key1, b"%PDF-1.4 bad", "application/pdf")
        async with factory() as session:
            await DocumentRepository(session).create(
                document_id=doc1,
                collection_id="default",
                filename="corrupt.pdf",
                content_type="application/pdf",
                file_size_bytes=12,
                sha256="d" * 64,
                s3_key=key1,
            )
        await queue.enqueue_parse_job(
            document_id=doc1,
            collection_id="default",
            s3_key=key1,
            filename="corrupt.pdf",
            content_type="application/pdf",
            sha256="d" * 64,
        )
        await worker.read_once()
        await worker.wait_in_flight()

        async with factory() as session:
            row1 = await DocumentRepository(session).get_by_id(doc1)
            assert row1 is not None and row1.status == DocumentStatus.failed.value
            assert row1.error_json is not None and row1.error_json["code"] == "PARSER_FAILED"

        dlq = await redis.xrange(constants.STREAM_PARSE_DEAD, min="-", max="+")
        assert len(dlq) == 1
        assert dlq[0][1][b"document_id"].decode() == str(doc1)

        # Part B: Transient failure leaves unacked on attempt 1, then DLQs on attempt 2 (max_attempts=2)
        processor.parser = _StubParser(fail_transient=True)
        doc2 = uuid4()
        key2 = constants.raw_s3_key("default", str(doc2), "flaky.pdf")
        await blob_store.put_object(key2, b"%PDF-1.4 flaky", "application/pdf")
        async with factory() as session:
            await DocumentRepository(session).create(
                document_id=doc2,
                collection_id="default",
                filename="flaky.pdf",
                content_type="application/pdf",
                file_size_bytes=14,
                sha256="e" * 64,
                s3_key=key2,
            )
        msg_id = await queue.enqueue_parse_job(
            document_id=doc2,
            collection_id="default",
            s3_key=key2,
            filename="flaky.pdf",
            content_type="application/pdf",
            sha256="e" * 64,
        )
        # Attempt 1 -> unacked, still not in DLQ
        await worker.read_once()
        await worker.wait_in_flight()
        pending_after_1 = await redis.xpending(
            constants.STREAM_PARSE, constants.GROUP_PARSE_WORKERS
        )
        assert pending_after_1["pending"] == 1
        assert len(await redis.xrange(constants.STREAM_PARSE_DEAD, min="-", max="+")) == 1

        # Attempt 2 (re-delivered at max_attempts=2) -> failed + DLQ + ACKed
        await processor.process(
            StreamMessage(
                msg_id=msg_id,
                fields={"document_id": str(doc2), "collection_id": "default"},
                delivery_count=2,
                consumer_name="test-parse-1",
            )
        )
        async with factory() as session:
            row2 = await DocumentRepository(session).get_by_id(doc2)
            assert row2 is not None and row2.status == DocumentStatus.failed.value

        assert len(await redis.xrange(constants.STREAM_PARSE_DEAD, min="-", max="+")) == 2
        pending_after_2 = await redis.xpending(
            constants.STREAM_PARSE, constants.GROUP_PARSE_WORKERS
        )
        assert pending_after_2["pending"] == 0
    finally:
        await redis.aclose()
        await engine.dispose()
