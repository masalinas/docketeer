"""Shared pytest fixtures and lightweight in-memory test doubles."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from uuid import UUID

import fakeredis.aioredis
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.core.config import Settings
from app.db.models import Base
from app.db.session import create_engine_and_sessionmaker
from app.main import create_app


@dataclass
class InMemoryBlobStore:
    """In-memory BlobStore double for fast isolated API tests."""

    objects: dict[str, tuple[bytes, str]] = field(default_factory=dict)
    fail_uploads: bool = False
    fail_deletes: bool = False
    fail_health: bool = False

    async def ensure_bucket(self) -> None:
        return None

    async def put_object(self, key: str, data: bytes, content_type: str) -> None:
        if self.fail_uploads:
            raise ConnectionError("S3 unavailable")
        self.objects[key] = (data, content_type)

    async def get_object(self, key: str) -> bytes | None:
        entry = self.objects.get(key)
        return entry[0] if entry else None

    async def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)

    async def delete_prefix(self, prefix: str) -> int:
        if self.fail_deletes:
            raise ConnectionError("S3 delete failed")
        keys = [k for k in self.objects if k.startswith(prefix)]
        for k in keys:
            del self.objects[k]
        return len(keys)

    async def health_check(self) -> None:
        if self.fail_health:
            raise ConnectionError("S3 unreachable")


@dataclass
class SpyVectorCleaner:
    """In-memory VectorCleanupPort double recording deleted document IDs."""

    enabled: bool = False
    fail_delete: bool = False
    fail_health: bool = False
    deleted_ids: list[UUID] = field(default_factory=list)

    @property
    def is_enabled(self) -> bool:
        return self.enabled

    async def delete_document_vectors(self, document_id: UUID) -> None:
        if self.fail_delete:
            raise ConnectionError("Qdrant unavailable")
        self.deleted_ids.append(document_id)

    async def health_check(self) -> None:
        if self.fail_health:
            raise ConnectionError("Qdrant unreachable")


@dataclass
class TestAppBundle:
    """Container exposing the wired test app and its underlying doubles."""

    __test__ = False

    app: FastAPI
    client: AsyncClient
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    blob_store: InMemoryBlobStore
    redis: fakeredis.aioredis.FakeRedis
    event_bus: RedisEventBus
    vector_cleanup: SpyVectorCleaner


@pytest.fixture
async def app_bundle() -> AsyncIterator[TestAppBundle]:
    engine, session_factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    blob_store = InMemoryBlobStore()
    redis = fakeredis.aioredis.FakeRedis()
    queue = RedisStreamQueue(redis)
    event_bus = RedisEventBus(redis, history_maxlen=100)
    vector_cleanup = SpyVectorCleaner(enabled=False)

    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url=None,
        embedding_base_url=None,
        llm_base_url=None,
        reranker_provider="disabled",
        poll_retry_after_seconds=2,
        sse_heartbeat_seconds=0.1,
        max_file_size_bytes=1024 * 1024,
        max_files_per_request=10,
    )

    application = create_app(
        app_settings=cfg,
        engine=engine,
        session_factory=session_factory,
        blob_store=blob_store,
        queue=queue,
        event_bus=event_bus,
        vector_cleanup=vector_cleanup,
        redis_client=redis,
    )

    async with application.router.lifespan_context(application):
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield TestAppBundle(
                app=application,
                client=client,
                engine=engine,
                session_factory=session_factory,
                blob_store=blob_store,
                redis=redis,
                event_bus=event_bus,
                vector_cleanup=vector_cleanup,
            )

    await redis.aclose()
    await engine.dispose()
