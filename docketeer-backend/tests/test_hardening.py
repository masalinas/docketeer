"""Tests for runtime hardening, CORS, correlation IDs, liveness probe, and Prometheus metrics."""

from __future__ import annotations

import fakeredis.aioredis
import structlog
from httpx import ASGITransport, AsyncClient

from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.core.config import Settings
from app.core.middleware import sanitize_request_id
from app.db.models import Base
from app.db.session import create_engine_and_sessionmaker
from app.main import create_app
from tests.conftest import InMemoryBlobStore, SpyVectorCleaner, TestAppBundle


async def test_request_id_propagated_and_generated(app_bundle: TestAppBundle) -> None:
    resp_echo = await app_bundle.client.get(
        "/api/v1/collections",
        headers={"X-Request-ID": "req-abc-123"},
    )
    assert resp_echo.status_code == 200
    assert resp_echo.headers["x-request-id"] == "req-abc-123"
    # Contextvars must be unbound after request finishes
    assert "request_id" not in structlog.contextvars.get_contextvars()

    resp_missing = await app_bundle.client.get("/api/v1/collections")
    assert resp_missing.status_code == 200
    generated = resp_missing.headers["x-request-id"]
    assert len(generated) == 32

    resp_unsafe = await app_bundle.client.get(
        "/api/v1/collections",
        headers={"X-Request-ID": "bad id with spaces;drop"},
    )
    assert resp_unsafe.status_code == 200
    assert resp_unsafe.headers["x-request-id"] != "bad id with spaces;drop"
    assert len(resp_unsafe.headers["x-request-id"]) == 32


def test_sanitize_request_id_edge_cases() -> None:
    assert sanitize_request_id("trace_01.ab-9") == "trace_01.ab-9"
    assert sanitize_request_id("a" * 129) != "a" * 129
    assert sanitize_request_id("bad\r\ninject") != "bad\r\ninject"
    assert len(sanitize_request_id(None)) == 32


async def test_security_headers_attached(app_bundle: TestAppBundle) -> None:
    resp = await app_bundle.client.get("/api/v1/collections")
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert resp.headers["cache-control"] == "no-store"


async def test_cors_allowed_origins_applied() -> None:
    engine, session_factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    redis = fakeredis.aioredis.FakeRedis()
    cfg = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        cors_allowed_origins="https://rag.example.com, https://admin.example.com",
    )
    application = create_app(
        app_settings=cfg,
        engine=engine,
        session_factory=session_factory,
        blob_store=InMemoryBlobStore(),
        queue=RedisStreamQueue(redis),
        event_bus=RedisEventBus(redis),
        vector_cleanup=SpyVectorCleaner(enabled=False),
        redis_client=redis,
    )

    async with application.router.lifespan_context(application):
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            allowed = await client.get(
                "/api/v1/collections",
                headers={"Origin": "https://rag.example.com"},
            )
            assert allowed.status_code == 200
            assert allowed.headers.get("access-control-allow-origin") == "https://rag.example.com"
            assert allowed.headers.get("x-content-type-options") == "nosniff"

            disallowed = await client.get(
                "/api/v1/collections",
                headers={"Origin": "https://evil.example.com"},
            )
            assert disallowed.status_code == 200
            assert "access-control-allow-origin" not in disallowed.headers

    await redis.aclose()
    await engine.dispose()


async def test_healthz_independent_of_downstream_stores(app_bundle: TestAppBundle) -> None:
    app_bundle.blob_store.fail_health = True
    resp = await app_bundle.client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_prometheus_metrics_and_openapi_exclusion(app_bundle: TestAppBundle) -> None:
    await app_bundle.client.get("/api/v1/collections")
    resp = await app_bundle.client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    body = resp.text
    assert "docketeer_http_requests_total" in body
    assert "docketeer_http_request_duration_seconds" in body
    assert 'route="/api/v1/collections"' in body

    openapi_paths = set(app_bundle.app.openapi()["paths"].keys())
    assert "/healthz" not in openapi_paths
    assert "/metrics" not in openapi_paths


async def test_metrics_disabled_returns_404() -> None:
    engine, session_factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    redis = fakeredis.aioredis.FakeRedis()
    cfg = Settings(database_url="sqlite+aiosqlite:///:memory:", metrics_enabled=False)
    application = create_app(
        app_settings=cfg,
        engine=engine,
        session_factory=session_factory,
        blob_store=InMemoryBlobStore(),
        queue=RedisStreamQueue(redis),
        event_bus=RedisEventBus(redis),
        vector_cleanup=SpyVectorCleaner(enabled=False),
        redis_client=redis,
    )

    async with application.router.lifespan_context(application):
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            resp = await client.get("/metrics")
            assert resp.status_code == 404

    await redis.aclose()
    await engine.dispose()
