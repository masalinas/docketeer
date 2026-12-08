"""Full end-to-end ingestion test: POST /documents -> worker-parse -> worker-embed -> Qdrant -> ready -> DELETE."""

from __future__ import annotations

import json

import httpx

from app.adapters.docling_parser import DoclingParser
from app.adapters.openai_embeddings import OpenAICompatibleEmbeddingProvider
from app.adapters.qdrant_store import QdrantVectorStore
from app.adapters.redis_queue import RedisStreamQueue
from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.core import constants
from app.workers.base import StreamWorker, StreamWorkerConfig
from app.workers.embed_processor import EmbedJobProcessor
from app.workers.parse_processor import ParseJobProcessor
from tests.conftest import TestAppBundle
from tests.test_qdrant_store import FakeAsyncQdrantClient


async def test_full_ingestion_pipeline_upload_parse_embed_ready_and_clean_delete(
    app_bundle: TestAppBundle,
) -> None:
    md_content = (
        b"# Security & Privacy Architecture\n\n"
        b"All customer documents stay inside private infrastructure with zero third-party egress.\n\n"
        b"## Retention Policy\n\n"
        b"Deleted documents are purged across PostgreSQL, SeaweedFS S3, and Qdrant vector indexes.\n\n"
        b"## Hybrid Indexing\n\n"
        b"Every chunk stores both a dense semantic embedding and a local CPU BM25 sparse vector.\n"
    )

    # 1. Create a custom collection and upload via POST /api/v1/documents
    col_resp = await app_bundle.client.post(
        "/api/v1/collections",
        json={"collection_id": "security", "name": "Security Docs"},
    )
    assert col_resp.status_code == 201

    upload_resp = await app_bundle.client.post(
        "/api/v1/documents",
        files=[("files", ("architecture.md", md_content, "text/markdown"))],
        data={"collection_id": "security"},
    )
    assert upload_resp.status_code == 202
    doc_id = upload_resp.json()["items"][0]["document_id"]

    # 2. Run Pool 1 (worker-parse) with real DoclingParser fast-markdown path
    queue = RedisStreamQueue(app_bundle.redis)
    parse_processor = ParseJobProcessor(
        redis=app_bundle.redis,
        session_factory=app_bundle.session_factory,
        blob_store=app_bundle.blob_store,
        queue=queue,
        event_bus=app_bundle.event_bus,
        parser=DoclingParser(ocr_mode="auto", chunk_max_tokens=256),
        max_attempts=3,
    )
    parse_worker = StreamWorker(
        redis=app_bundle.redis,
        config=StreamWorkerConfig(
            stream_name=constants.STREAM_PARSE,
            dead_letter_stream=constants.STREAM_PARSE_DEAD,
            group_name=constants.GROUP_PARSE_WORKERS,
            lock_prefix=constants.LOCK_PREFIX_PARSE,
            concurrency=1,
            batch_size=4,
            block_ms=50,
        ),
        handler=parse_processor.process,
        consumer_name="e2e-parse-worker",
    )
    await parse_worker.ensure_group()
    assert await parse_worker.read_once() == 1
    await parse_worker.wait_in_flight()

    # 3. Run Pool 2 (worker-embed) with OpenAICompatibleEmbeddingProvider (MockTransport),
    #    FastEmbedSparseEncoder (hash_bm25), and QdrantVectorStore (FakeAsyncQdrantClient)
    async def mock_embed_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        inputs = body["input"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": idx, "embedding": [float(len(text)), 0.25, 0.5, 0.75]}
                    for idx, text in enumerate(inputs)
                ]
            },
        )

    mock_http_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_embed_handler))
    embedder = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock-ollama/v1",
        model="nomic-embed-text",
        dimension=4,
        batch_size=2,
        client=mock_http_client,
    )
    sparse_encoder = FastEmbedSparseEncoder(mode="hash_bm25")
    fake_qdrant = FakeAsyncQdrantClient()
    vector_store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="nomic-embed-text",
        dimension=4,
        alias_name="chunks_active",
        client=fake_qdrant,
    )
    # Wire vector_store as the API's VectorCleanupPort so DELETE exercises real Qdrant cleanup
    app_bundle.app.state.ingestion_service.vector_cleanup = vector_store

    embed_processor = EmbedJobProcessor(
        redis=app_bundle.redis,
        session_factory=app_bundle.session_factory,
        blob_store=app_bundle.blob_store,
        event_bus=app_bundle.event_bus,
        embedding_provider=embedder,
        sparse_encoder=sparse_encoder,
        vector_store=vector_store,
        batch_size=2,
        max_attempts=3,
    )
    embed_worker = StreamWorker(
        redis=app_bundle.redis,
        config=StreamWorkerConfig(
            stream_name=constants.STREAM_EMBED,
            dead_letter_stream=constants.STREAM_EMBED_DEAD,
            group_name=constants.GROUP_EMBED_WORKERS,
            lock_prefix=constants.LOCK_PREFIX_EMBED,
            concurrency=1,
            batch_size=4,
            block_ms=50,
        ),
        handler=embed_processor.process,
        consumer_name="e2e-embed-worker",
    )
    try:
        await embed_worker.ensure_group()
        assert await embed_worker.read_once() == 1
        await embed_worker.wait_in_flight()

        # 4. Verify hybrid vectors in Qdrant
        physical = "chunks_nomic_embed_text_4"
        assert fake_qdrant.aliases["chunks_active"] == physical
        indexed_points = list(fake_qdrant.points[physical].values())
        assert len(indexed_points) == 3
        for pt in indexed_points:
            assert pt.payload is not None
            assert pt.payload["document_id"] == doc_id
            assert pt.payload["collection_id"] == "security"
            assert pt.payload["filename"] == "architecture.md"
            assert isinstance(pt.vector, dict)
            assert len(pt.vector["dense"]) == 4
            assert len(pt.vector["sparse"].indices) > 0

        # 5. Verify GET /api/v1/documents/{id} and /status reflect ready + progress 100.0 + completed_at
        detail_resp = await app_bundle.client.get(f"/api/v1/documents/{doc_id}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["status"] == "ready"
        assert detail["chunk_count"] == 3
        assert detail["completed_at"] is not None

        status_resp = await app_bundle.client.get(f"/api/v1/documents/{doc_id}/status")
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["status"] == "ready"
        assert status_body["progress"] == 100.0

        # 6. Verify complete ordered SSE lifecycle in events:history
        history = await app_bundle.redis.xrange(constants.STREAM_EVENTS_HISTORY, min="-", max="+")
        status_sequence = [
            json.loads(fields[b"payload"].decode())["status"]
            for _, fields in history
            if fields[b"event"].decode() == "document.status_changed"
        ]
        assert status_sequence == [
            "queued",
            "parsing",
            "chunking",
            "embedding",
            "indexing",
            "ready",
        ]
        progress_events = [
            json.loads(fields[b"payload"].decode())
            for _, fields in history
            if fields[b"event"].decode() == "document.progress"
        ]
        assert any(
            ev["stage"] == "embedding" and ev["processed_units"] == 3 for ev in progress_events
        )

        # 7. Verify both stream PELs are empty (fully XACKed)
        parse_pending = await app_bundle.redis.xpending(
            constants.STREAM_PARSE, constants.GROUP_PARSE_WORKERS
        )
        embed_pending = await app_bundle.redis.xpending(
            constants.STREAM_EMBED, constants.GROUP_EMBED_WORKERS
        )
        assert parse_pending["pending"] == 0
        assert embed_pending["pending"] == 0

        # 8. DELETE /api/v1/documents/{id} cleans raw/ + parsed/ S3 objects, PostgreSQL, and Qdrant
        del_resp = await app_bundle.client.delete(f"/api/v1/documents/{doc_id}")
        assert del_resp.status_code == 204
        assert app_bundle.blob_store.objects == {}
        assert fake_qdrant.points[physical] == {}

        after_del = await app_bundle.client.get(f"/api/v1/documents/{doc_id}")
        assert after_del.status_code == 404
    finally:
        await mock_http_client.aclose()
