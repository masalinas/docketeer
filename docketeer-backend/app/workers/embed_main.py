"""Standalone daemon entrypoint for Pool 2 (worker-embed): `python -m app.workers.embed_main`."""

from __future__ import annotations

import asyncio

from redis.asyncio import Redis

from app.adapters.provider_factory import build_embedding_provider, close_if_closable
from app.adapters.qdrant_store import QdrantVectorStore
from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.s3_blob_store import S3BlobStore
from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.core import constants
from app.core.config import Settings, settings
from app.core.logging import configure_logging, logger
from app.db.session import create_engine_and_sessionmaker
from app.workers.base import StreamWorker, StreamWorkerConfig
from app.workers.embed_processor import EmbedJobProcessor


async def run_embed_worker(cfg: Settings | None = None) -> None:
    """Wire adapters and run the Pool 2 embed worker until SIGTERM/SIGINT."""
    app_cfg = cfg or settings
    configure_logging(app_cfg.log_level, app_cfg.debug)

    qdrant_url = app_cfg.qdrant_url or "http://localhost:6333"

    engine, session_factory = create_engine_and_sessionmaker(
        app_cfg.database_url,
        pool_size=max(2, app_cfg.embed_worker_concurrency * 2),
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
    event_bus = RedisEventBus(redis, history_maxlen=app_cfg.sse_history_maxlen)
    embedding_provider = build_embedding_provider(
        app_cfg, default_base_url="http://localhost:11434/v1"
    )
    assert embedding_provider is not None
    sparse_encoder = FastEmbedSparseEncoder(
        mode=app_cfg.sparse_encoder,
        fallback_to_hash=False,
    )
    vector_store = QdrantVectorStore(
        qdrant_url=qdrant_url,
        model_name=app_cfg.embedding_model,
        dimension=app_cfg.embedding_dimension,
        alias_name=app_cfg.qdrant_collection,
        api_key=app_cfg.qdrant_api_key,
        prefer_grpc=app_cfg.qdrant_prefer_grpc,
        quantization_enabled=app_cfg.qdrant_quantization_enabled,
        upsert_batch_size=app_cfg.qdrant_upsert_batch_size,
        auto_switch_alias=app_cfg.qdrant_auto_switch_alias,
    )

    try:
        await blob_store.ensure_bucket()
    except Exception as exc:
        logger.warning("embed_worker_s3_bucket_init_warning", error=str(exc))

    try:
        await vector_store.ensure_collection(app_cfg.embedding_dimension)
    except Exception as exc:
        logger.warning("embed_worker_qdrant_init_warning", error=str(exc))

    processor = EmbedJobProcessor(
        redis=redis,
        session_factory=session_factory,
        blob_store=blob_store,
        event_bus=event_bus,
        embedding_provider=embedding_provider,
        sparse_encoder=sparse_encoder,
        vector_store=vector_store,
        batch_size=app_cfg.embedding_batch_size,
        max_attempts=app_cfg.embed_worker_max_attempts,
        lock_ttl_seconds=app_cfg.embed_worker_lock_ttl_seconds,
    )

    worker_cfg = StreamWorkerConfig(
        stream_name=constants.STREAM_EMBED,
        dead_letter_stream=constants.STREAM_EMBED_DEAD,
        group_name=constants.GROUP_EMBED_WORKERS,
        lock_prefix=constants.LOCK_PREFIX_EMBED,
        concurrency=app_cfg.embed_worker_concurrency,
        batch_size=app_cfg.embed_worker_batch_size,
        block_ms=app_cfg.embed_worker_block_ms,
        claim_idle_ms=app_cfg.embed_worker_claim_idle_ms,
        autoclaim_interval_seconds=app_cfg.embed_worker_autoclaim_interval_seconds,
        max_attempts=app_cfg.embed_worker_max_attempts,
        lock_ttl_seconds=app_cfg.embed_worker_lock_ttl_seconds,
        heartbeat_file=app_cfg.embed_worker_heartbeat_file,
        shutdown_grace_seconds=app_cfg.embed_worker_shutdown_grace_seconds,
    )
    worker = StreamWorker(redis=redis, config=worker_cfg, handler=processor.process)

    try:
        await worker.run_with_signals()
    finally:
        await close_if_closable(embedding_provider)
        await vector_store.close()
        await redis.aclose()
        await engine.dispose()


def main() -> None:
    asyncio.run(run_embed_worker())


if __name__ == "__main__":
    main()
