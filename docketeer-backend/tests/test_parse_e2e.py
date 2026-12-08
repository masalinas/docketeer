"""End-to-end integration test: API upload -> worker-parse -> S3 parsed artifacts -> stream:embed -> DELETE."""

from __future__ import annotations

import json
from uuid import UUID

from app.adapters.docling_parser import DoclingParser
from app.adapters.redis_queue import RedisStreamQueue
from app.core import constants
from app.workers.base import StreamWorker, StreamWorkerConfig
from app.workers.parse_processor import ParseJobProcessor
from tests.conftest import TestAppBundle


async def test_upload_to_worker_parse_to_stream_embed_and_clean_delete(
    app_bundle: TestAppBundle,
) -> None:
    md_content = (
        b"# Data Processing Agreement\n\n"
        b"Personal data is encrypted at rest and in transit.\n\n"
        b"## Breach Notification\n\n"
        b"Security incidents are reported within 48 hours of confirmation.\n"
    )

    # 1. Upload via FastAPI POST /api/v1/documents
    upload_resp = await app_bundle.client.post(
        "/api/v1/documents",
        files=[("files", ("dpa.md", md_content, "text/markdown"))],
        data={"collection_id": "default"},
    )
    assert upload_resp.status_code == 202
    doc_id = upload_resp.json()["items"][0]["document_id"]

    # 2. Run Pool 1 worker-parse with real DoclingParser (fast-markdown path)
    queue = RedisStreamQueue(app_bundle.redis)
    processor = ParseJobProcessor(
        redis=app_bundle.redis,
        session_factory=app_bundle.session_factory,
        blob_store=app_bundle.blob_store,
        queue=queue,
        event_bus=app_bundle.event_bus,
        parser=DoclingParser(ocr_mode="auto", chunk_max_tokens=256),
        max_attempts=3,
    )
    worker = StreamWorker(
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
        handler=processor.process,
        consumer_name="e2e-parse-worker",
    )
    await worker.ensure_group()
    await worker.read_once()
    await worker.wait_in_flight()

    # 3. Verify S3 parsed/{doc_id}/ artifacts
    md_obj = await app_bundle.blob_store.get_object(constants.parsed_md_key(doc_id))
    json_obj = await app_bundle.blob_store.get_object(constants.parsed_json_key(doc_id))
    chunks_obj = await app_bundle.blob_store.get_object(constants.parsed_chunks_key(doc_id))
    assert md_obj is not None and b"Breach Notification" in md_obj
    assert json_obj is not None and json.loads(json_obj)["engine"] == "fast-markdown"
    assert chunks_obj is not None
    chunks = [json.loads(line) for line in chunks_obj.decode().splitlines() if line.strip()]
    assert len(chunks) == 2
    assert chunks[1]["section"] == "Data Processing Agreement > Breach Notification"

    # 4. Verify GET /api/v1/documents/{id} reflects status='embedding' and chunk_count=2
    detail_resp = await app_bundle.client.get(f"/api/v1/documents/{doc_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["status"] == "embedding"
    assert detail["chunk_count"] == 2

    # 5. Verify stream:embed job enqueued and SSE history recorded full lifecycle
    embed_msgs = await app_bundle.redis.xrange(constants.STREAM_EMBED, min="-", max="+")
    assert len(embed_msgs) == 1
    assert embed_msgs[0][1][b"document_id"].decode() == doc_id
    assert embed_msgs[0][1][b"chunks_s3_key"].decode() == f"parsed/{doc_id}/chunks.jsonl"

    history = await app_bundle.redis.xrange(constants.STREAM_EVENTS_HISTORY, min="-", max="+")
    statuses = [
        json.loads(fields[b"payload"].decode())["status"]
        for _, fields in history
        if fields[b"event"].decode() == "document.status_changed"
    ]
    assert statuses == ["queued", "parsing", "chunking", "embedding"]

    # 6. Verify DELETE /api/v1/documents/{id} cleans BOTH raw/ and parsed/ prefixes in S3
    del_resp = await app_bundle.client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 204
    assert UUID(doc_id) in app_bundle.vector_cleanup.deleted_ids
    assert app_bundle.blob_store.objects == {}
