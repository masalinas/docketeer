"""Unit tests for Redis Queue, Redis EventBus (Pub/Sub + replay + heartbeats), S3, and Qdrant adapters."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import fakeredis.aioredis
from botocore.exceptions import ClientError

from app.adapters.qdrant_cleanup import QdrantVectorCleaner
from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.adapters.s3_blob_store import S3BlobStore
from app.core import constants
from app.models.common import DocumentStatus


async def test_redis_stream_queue_enqueues_parse_job() -> None:
    redis = fakeredis.aioredis.FakeRedis()
    queue = RedisStreamQueue(redis)
    doc_id = uuid4()

    msg_id = await queue.enqueue_parse_job(
        document_id=doc_id,
        collection_id="legal",
        s3_key=f"raw/legal/{doc_id}/doc.pdf",
        filename="doc.pdf",
        content_type="application/pdf",
        sha256="a" * 64,
    )
    assert msg_id
    await queue.health_check()

    entries = await redis.xrange(constants.STREAM_PARSE, min="-", max="+")
    assert len(entries) == 1
    _, fields = entries[0]
    assert fields[b"document_id"].decode() == str(doc_id)
    assert fields[b"collection_id"].decode() == "legal"
    assert fields[b"filename"].decode() == "doc.pdf"

    embed_id = await queue.enqueue_embed_job(
        document_id=doc_id,
        collection_id="legal",
        chunks_s3_key=constants.parsed_chunks_key(str(doc_id)),
        chunk_count=12,
        filename="doc.pdf",
    )
    assert embed_id
    embed_entries = await redis.xrange(constants.STREAM_EMBED, min="-", max="+")
    assert len(embed_entries) == 1
    _, embed_fields = embed_entries[0]
    assert embed_fields[b"document_id"].decode() == str(doc_id)
    assert embed_fields[b"chunk_count"].decode() == "12"
    assert embed_fields[b"chunks_s3_key"].decode() == f"parsed/{doc_id}/chunks.jsonl"
    await redis.aclose()


async def test_redis_event_bus_replay_filtering_and_heartbeat() -> None:
    redis = fakeredis.aioredis.FakeRedis()
    bus = RedisEventBus(redis, history_maxlen=100)
    doc_a = uuid4()
    doc_b = uuid4()

    ev1_id = await bus.publish_status_changed(
        document_id=doc_a,
        collection_id="legal",
        previous_status=None,
        status=DocumentStatus.queued,
    )
    ev2_id = await bus.publish_progress(
        document_id=doc_a,
        collection_id="legal",
        stage=DocumentStatus.parsing,
        processed_units=3,
        total_units=10,
    )
    await bus.publish_status_changed(
        document_id=doc_b,
        collection_id="default",
        previous_status=None,
        status=DocumentStatus.queued,
    )

    # Replay after ev1_id filtered to collection_id='legal' -> should receive ev2_id then heartbeat
    received = []
    stream = bus.subscribe(
        collection_id="legal",
        last_event_id=ev1_id,
        heartbeat_seconds=0.1,
    )
    async for msg in stream:
        received.append(msg)
        if len(received) == 2:
            break

    assert received[0].event == "document.progress"
    assert received[0].event_id == ev2_id
    payload = json.loads(received[0].data)
    assert payload["percent"] == 30.0
    assert payload["collection_id"] == "legal"

    assert received[1].event == "heartbeat"
    assert received[1].event_id is None
    hb_payload = json.loads(received[1].data)
    assert "server_time_ms" in hb_payload
    await redis.aclose()


async def test_redis_event_bus_live_pubsub_delivery() -> None:
    redis = fakeredis.aioredis.FakeRedis()
    bus = RedisEventBus(redis)
    doc_id = uuid4()
    received = []

    async def _consume() -> None:
        async for msg in bus.subscribe(collection_id="legal", heartbeat_seconds=5.0):
            received.append(msg)
            break

    consumer = asyncio.create_task(_consume())
    await asyncio.sleep(0.05)

    # Event in other collection should be ignored
    await bus.publish_status_changed(
        document_id=uuid4(),
        collection_id="default",
        previous_status=None,
        status=DocumentStatus.queued,
    )
    # Matching event should be delivered
    ev_id = await bus.publish_status_changed(
        document_id=doc_id,
        collection_id="legal",
        previous_status=None,
        status=DocumentStatus.queued,
    )
    await asyncio.wait_for(consumer, timeout=2.0)

    assert len(received) == 1
    assert received[0].event == "document.status_changed"
    assert received[0].event_id == ev_id
    assert json.loads(received[0].data)["document_id"] == str(doc_id)
    await redis.aclose()


async def test_s3_blob_store_operations_with_mock_client() -> None:
    objects: dict[str, bytes] = {}
    bucket_created = False

    class _FakeBody:
        def __init__(self, data: bytes) -> None:
            self._data = data

        async def read(self) -> bytes:
            return self._data

    class _FakeS3Client:
        async def head_bucket(self, Bucket: str) -> None:
            if not bucket_created:
                raise ClientError({"Error": {"Code": "404"}}, "HeadBucket")

        async def create_bucket(self, Bucket: str) -> None:
            nonlocal bucket_created
            bucket_created = True

        async def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
            objects[Key] = Body

        async def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
            if Key not in objects:
                raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
            return {"Body": _FakeBody(objects[Key])}

        async def delete_object(self, Bucket: str, Key: str) -> None:
            objects.pop(Key, None)

        async def list_objects_v2(self, Bucket: str, Prefix: str) -> dict[str, Any]:
            matched = [{"Key": k} for k in objects if k.startswith(Prefix)]
            return {"Contents": matched, "IsTruncated": False}

        async def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> None:
            for item in Delete["Objects"]:
                objects.pop(item["Key"], None)

    class _FakeSession:
        @asynccontextmanager
        async def client(self, service: str, **kwargs: Any):
            yield _FakeS3Client()

    store = S3BlobStore(bucket="docketeer-test", endpoint_url="http://localhost:8333")
    store._session = _FakeSession()  # type: ignore[assignment]

    await store.ensure_bucket()
    await store.health_check()
    await store.put_object("raw/default/1/a.pdf", b"%PDF-1.4", "application/pdf")
    await store.put_object("raw/default/1/b.pdf", b"%PDF-1.7", "application/pdf")
    assert await store.get_object("raw/default/1/a.pdf") == b"%PDF-1.4"
    assert await store.get_object("raw/default/1/missing.pdf") is None

    deleted = await store.delete_prefix("raw/default/1/")
    assert deleted == 2
    assert objects == {}


async def test_qdrant_cleanup_noop_when_unconfigured() -> None:
    cleaner = QdrantVectorCleaner(qdrant_url=None)
    assert cleaner.is_enabled is False
    await cleaner.delete_document_vectors(uuid4())
    await cleaner.health_check()
    await cleaner.close()
