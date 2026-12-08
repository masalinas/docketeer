"""Standalone daemon entrypoint for Pool 1 (worker-parse): `python -m app.workers.parse_main`."""

from __future__ import annotations

import asyncio

from redis.asyncio import Redis

from app.adapters.docling_parser import DoclingParser
from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.adapters.s3_blob_store import S3BlobStore
from app.core import constants
from app.core.config import Settings, settings
from app.core.logging import configure_logging, logger
from app.db.session import create_engine_and_sessionmaker
from app.workers.base import StreamWorker, StreamWorkerConfig
from app.workers.parse_processor import ParseJobProcessor


async def run_parse_worker(cfg: Settings | None = None) -> None:
    """Wire adapters and run the Pool 1 parse worker until SIGTERM/SIGINT."""
    app_cfg = cfg or settings
    configure_logging(app_cfg.log_level, app_cfg.debug)

    engine, session_factory = create_engine_and_sessionmaker(
        app_cfg.database_url,
        pool_size=max(2, app_cfg.parse_worker_concurrency * 2),
        max_overflow=5,
        echo=app_cfg.debug,
    )
    redis = Redis.from_url(app_cfg.redis_url, decode_responses=False)
    blob_store = S3BlobStore(
        bucket=app_cfg.s3_bucket,
        endpoint_url=app_cfg.s3_endpoint_url,
        access_key=app_cfg.s3_access_key,
        secret_key=app_cfg.s3_secret_key,
        region=app_cfg.s3_region,
    )
    queue = RedisStreamQueue(redis)
    event_bus = RedisEventBus(redis, history_maxlen=app_cfg.sse_history_maxlen)
    parser = DoclingParser(
        ocr_mode=app_cfg.docling_ocr_mode,
        ocr_text_threshold=app_cfg.docling_ocr_text_threshold,
        chunk_max_tokens=app_cfg.chunk_max_tokens,
        chunk_merge_peers=app_cfg.chunk_merge_peers,
        artifacts_path=app_cfg.docling_artifacts_path,
    )

    try:
        await blob_store.ensure_bucket()
    except Exception as exc:
        logger.warning("parse_worker_s3_bucket_init_warning", error=str(exc))

    processor = ParseJobProcessor(
        redis=redis,
        session_factory=session_factory,
        blob_store=blob_store,
        queue=queue,
        event_bus=event_bus,
        parser=parser,
        max_attempts=app_cfg.parse_worker_max_attempts,
        lock_ttl_seconds=app_cfg.parse_worker_lock_ttl_seconds,
    )

    worker_cfg = StreamWorkerConfig(
        stream_name=constants.STREAM_PARSE,
        dead_letter_stream=constants.STREAM_PARSE_DEAD,
        group_name=constants.GROUP_PARSE_WORKERS,
        lock_prefix=constants.LOCK_PREFIX_PARSE,
        concurrency=app_cfg.parse_worker_concurrency,
        batch_size=app_cfg.parse_worker_batch_size,
        block_ms=app_cfg.parse_worker_block_ms,
        claim_idle_ms=app_cfg.parse_worker_claim_idle_ms,
        autoclaim_interval_seconds=app_cfg.parse_worker_autoclaim_interval_seconds,
        max_attempts=app_cfg.parse_worker_max_attempts,
        lock_ttl_seconds=app_cfg.parse_worker_lock_ttl_seconds,
        heartbeat_file=app_cfg.parse_worker_heartbeat_file,
        shutdown_grace_seconds=app_cfg.parse_worker_shutdown_grace_seconds,
    )
    worker = StreamWorker(redis=redis, config=worker_cfg, handler=processor.process)

    try:
        await worker.run_with_signals()
    finally:
        await redis.aclose()
        await engine.dispose()


def main() -> None:
    asyncio.run(run_parse_worker())


if __name__ == "__main__":
    main()
