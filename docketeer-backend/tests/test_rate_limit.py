"""Tests for distributed Redis-backed fixed-window rate limiting middleware."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import fakeredis.aioredis
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.core.config import Settings
from app.db.models import Base
from app.db.session import create_engine_and_sessionmaker
from app.main import create_app
from tests.conftest import InMemoryBlobStore, SpyVectorCleaner


class BrokenRedisClient:
    """Stub Redis client simulating transient connection outages."""

    async def incr(self, key: str) -> int:
        raise RedisConnectionError("valkey unreachable")

    async def expire(self, key: str, seconds: int) -> bool:
        raise RedisConnectionError("valkey unreachable")

    async def aclose(self) -> None:
        return None


@asynccontextmanager
async def _rate_limited_client(
    *,
    upload_limit: int = 2,
    query_limit: int = 2,
    trust_proxy_headers: bool = False,
    fail_open: bool = True,
    broken_redis: bool = False,
) -> AsyncIterator[AsyncClient]:
    engine, session_factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    fake_redis = fakeredis.aioredis.FakeRedis()
    queue = RedisStreamQueue(fake_redis)
    event_bus = RedisEventBus(fake_redis)

    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url=None,
        embedding_base_url=None,
        llm_base_url=None,
        reranker_provider="disabled",
        rate_limit_enabled=True,
        rate_limit_window_seconds=60,
        rate_limit_upload_per_minute=upload_limit,
        rate_limit_query_per_minute=query_limit,
        trust_proxy_headers=trust_proxy_headers,
        rate_limit_fail_open=fail_open,
    )
    application = create_app(
        app_settings=cfg,
        engine=engine,
        session_factory=session_factory,
        blob_store=InMemoryBlobStore(),
        queue=queue,
        event_bus=event_bus,
        vector_cleanup=SpyVectorCleaner(enabled=False),
        redis_client=BrokenRedisClient() if broken_redis else fake_redis,  # type: ignore[arg-type]
    )

    try:
        async with application.router.lifespan_context(application):
            async with AsyncClient(
                transport=ASGITransport(app=application), base_url="http://test"
            ) as client:
                yield client
    finally:
        await fake_redis.aclose()
        await engine.dispose()


async def test_upload_rate_limit_enforced_with_contract_429() -> None:
    async with _rate_limited_client(upload_limit=2) as client:
        for expected_remaining in ("1", "0"):
            resp = await client.post(
                "/api/v1/documents",
                files={"files": ("doc.txt", b"hello docketeer", "text/plain")},
            )
            assert resp.status_code == 202
            assert resp.headers["x-ratelimit-limit"] == "2"
            assert resp.headers["x-ratelimit-remaining"] == expected_remaining
            assert int(resp.headers["x-ratelimit-reset"]) > 0

        blocked = await client.post(
            "/api/v1/documents",
            files={"files": ("doc2.txt", b"third upload", "text/plain")},
        )
        assert blocked.status_code == 429
        payload = blocked.json()
        assert payload["code"] == "RATE_LIMITED"
        assert int(blocked.headers["retry-after"]) >= 1
        assert blocked.headers["x-ratelimit-remaining"] == "0"
        assert "x-request-id" in blocked.headers
        assert blocked.headers["x-content-type-options"] == "nosniff"


async def test_query_rate_limit_per_forwarded_client() -> None:
    async with _rate_limited_client(query_limit=1, trust_proxy_headers=True) as client:
        # First request from client A consumes quota (returns 503 because vector store unconfigured,
        # which still counts toward the rate-limit window)
        r1 = await client.post(
            "/api/v1/query",
            json={"query": "What is Docketeer?", "stream": False},
            headers={"X-Forwarded-For": "203.0.113.10, 10.0.0.1"},
        )
        assert r1.status_code != 429
        assert r1.headers["x-ratelimit-limit"] == "1"
        assert r1.headers["x-ratelimit-remaining"] == "0"

        # Second request from client A is rejected with 429
        r2 = await client.post(
            "/api/v1/query",
            json={"query": "Second attempt", "stream": False},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert r2.status_code == 429
        assert r2.json()["code"] == "RATE_LIMITED"
        assert int(r2.headers["retry-after"]) >= 1

        # Request from client B has its own quota and is NOT rate-limited
        r3 = await client.post(
            "/api/v1/query",
            json={"query": "Client B query", "stream": False},
            headers={"X-Forwarded-For": "198.51.100.42"},
        )
        assert r3.status_code != 429
        assert r3.headers["x-ratelimit-remaining"] == "0"


async def test_rate_limit_fail_open_when_redis_unavailable() -> None:
    async with _rate_limited_client(upload_limit=1, fail_open=True, broken_redis=True) as client:
        resp = await client.post(
            "/api/v1/documents",
            files={"files": ("doc.txt", b"resilient upload", "text/plain")},
        )
        assert resp.status_code == 202


async def test_rate_limit_fail_closed_when_configured() -> None:
    async with _rate_limited_client(upload_limit=1, fail_open=False, broken_redis=True) as client:
        resp = await client.post(
            "/api/v1/documents",
            files={"files": ("doc.txt", b"blocked upload", "text/plain")},
        )
        assert resp.status_code == 503
        assert resp.json()["code"] == "INTERNAL_ERROR"
