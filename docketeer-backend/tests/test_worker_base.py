"""Unit tests for reusable Redis Streams worker runtime, locks, XAUTOCLAIM, and graceful shutdown."""

from __future__ import annotations

import asyncio
from pathlib import Path

import fakeredis.aioredis

from app.workers.base import (
    DocumentLockLease,
    StreamMessage,
    StreamWorker,
    StreamWorkerConfig,
)


async def test_parallel_consumers_distribute_messages_without_duplicates() -> None:
    redis = fakeredis.aioredis.FakeRedis()
    cfg = StreamWorkerConfig(
        stream_name="stream:test:parallel",
        dead_letter_stream="stream:test:dead",
        group_name="workers:test",
        lock_prefix="doc:lock:test",
        concurrency=2,
        batch_size=2,
        block_ms=50,
    )

    processed: list[tuple[str, str]] = []

    async def _handler(msg: StreamMessage) -> None:
        processed.append((msg.consumer_name, msg.fields["document_id"]))
        await redis.xack(cfg.stream_name, cfg.group_name, msg.msg_id)

    w1 = StreamWorker(redis=redis, config=cfg, handler=_handler, consumer_name="worker-1")
    w2 = StreamWorker(redis=redis, config=cfg, handler=_handler, consumer_name="worker-2")
    await w1.ensure_group()
    await w2.ensure_group()  # idempotent BUSYGROUP ignore

    for i in range(6):
        await redis.xadd(cfg.stream_name, {"document_id": f"doc-{i}"})

    # Alternate reads from both workers
    for _ in range(4):
        await w1.read_once()
        await w2.read_once()
    await w1.wait_in_flight()
    await w2.wait_in_flight()

    doc_ids = [doc_id for _, doc_id in processed]
    assert sorted(doc_ids) == [f"doc-{i}" for i in range(6)]
    assert len(doc_ids) == len(set(doc_ids))
    await redis.aclose()


async def test_document_lock_lease_prevents_concurrent_contention_and_releases() -> None:
    redis = fakeredis.aioredis.FakeRedis()
    lock_key = "doc:lock:parse:doc-1"

    async with DocumentLockLease(
        redis=redis,
        lock_key=lock_key,
        consumer_name="worker-a",
        stream_name="stream:parse",
        group_name="workers:parse",
        msg_id="1-0",
        ttl_seconds=10,
        renewal_interval_seconds=0.05,
    ) as lease_a:
        assert lease_a.acquired is True

        # Second consumer cannot acquire while lease_a is active
        async with DocumentLockLease(
            redis=redis,
            lock_key=lock_key,
            consumer_name="worker-b",
            stream_name="stream:parse",
            group_name="workers:parse",
            msg_id="1-0",
            ttl_seconds=10,
        ) as lease_b:
            assert lease_b.acquired is False

        await asyncio.sleep(0.08)

    # After exit, lock is released cleanly and worker-b can acquire it
    async with DocumentLockLease(
        redis=redis,
        lock_key=lock_key,
        consumer_name="worker-b",
        stream_name="stream:parse",
        group_name="workers:parse",
        msg_id="1-0",
        ttl_seconds=10,
    ) as lease_b2:
        assert lease_b2.acquired is True

    await redis.aclose()


async def test_xautoclaim_recovers_orphan_message_from_crashed_worker() -> None:
    redis = fakeredis.aioredis.FakeRedis()
    cfg = StreamWorkerConfig(
        stream_name="stream:test:orphan",
        dead_letter_stream="stream:test:orphan:dead",
        group_name="workers:test",
        lock_prefix="doc:lock:test",
        concurrency=1,
        batch_size=4,
        block_ms=50,
        claim_idle_ms=10,
    )

    reclaimed_docs: list[tuple[str, int]] = []

    async def _crash_handler(msg: StreamMessage) -> None:
        # Simulate crash: do NOT xack
        return None

    async def _healthy_handler(msg: StreamMessage) -> None:
        reclaimed_docs.append((msg.fields["document_id"], msg.delivery_count))
        await redis.xack(cfg.stream_name, cfg.group_name, msg.msg_id)

    crashed = StreamWorker(redis=redis, config=cfg, handler=_crash_handler, consumer_name="dead-w")
    healthy = StreamWorker(
        redis=redis, config=cfg, handler=_healthy_handler, consumer_name="live-w"
    )
    await crashed.ensure_group()
    await redis.xadd(cfg.stream_name, {"document_id": "orphan-1"})

    await crashed.read_once()
    await crashed.wait_in_flight()
    await asyncio.sleep(0.03)

    count = await healthy.reclaim_orphans_once()
    await healthy.wait_in_flight()
    assert count == 1
    assert len(reclaimed_docs) == 1
    assert reclaimed_docs[0][0] == "orphan-1"
    assert reclaimed_docs[0][1] >= 2
    await redis.aclose()


async def test_graceful_shutdown_drains_in_flight_job_and_writes_heartbeat(tmp_path: Path) -> None:
    redis = fakeredis.aioredis.FakeRedis()
    hb_file = tmp_path / "worker.hb"
    cfg = StreamWorkerConfig(
        stream_name="stream:test:graceful",
        dead_letter_stream="stream:test:graceful:dead",
        group_name="workers:test",
        lock_prefix="doc:lock:test",
        concurrency=1,
        batch_size=1,
        block_ms=50,
        autoclaim_interval_seconds=10.0,
        heartbeat_file=str(hb_file),
        heartbeat_interval_seconds=0.05,
        shutdown_grace_seconds=5.0,
    )

    started = asyncio.Event()
    finished = asyncio.Event()

    async def _slow_handler(msg: StreamMessage) -> None:
        started.set()
        await asyncio.sleep(0.15)
        await redis.xack(cfg.stream_name, cfg.group_name, msg.msg_id)
        finished.set()

    worker = StreamWorker(redis=redis, config=cfg, handler=_slow_handler, consumer_name="grace-w")
    await worker.ensure_group()
    await redis.xadd(cfg.stream_name, {"document_id": "slow-doc"})

    stop_event = asyncio.Event()
    run_task = asyncio.create_task(worker.run(stop_event))
    await asyncio.wait_for(started.wait(), timeout=2.0)

    # Trigger shutdown while handler is still running
    stop_event.set()
    await asyncio.wait_for(run_task, timeout=3.0)

    assert finished.is_set()
    assert hb_file.is_file()
    await redis.aclose()
