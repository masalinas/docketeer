"""Live dependency health probe service for GET /api/v1/health."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.session import ping_database
from app.models.health import (
    DependencyHealth,
    DependencyHealthStatus,
    HealthDependencies,
    HealthResponse,
    OverallHealthStatus,
)
from app.ports.blob_store import BlobStore
from app.ports.embeddings import EmbeddingProvider
from app.ports.llm import LLMProvider
from app.ports.queue import QueueBackend
from app.ports.reranker import RerankerProvider
from app.ports.vector_cleanup import VectorCleanupPort


async def _run_probe(
    fn: Callable[[], Awaitable[None]],
    timeout_seconds: float,
) -> DependencyHealth:
    start = time.perf_counter()
    try:
        await asyncio.wait_for(fn(), timeout=timeout_seconds)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return DependencyHealth(
            status=DependencyHealthStatus.ok,
            latency_ms=elapsed_ms,
            message=None,
        )
    except Exception as exc:
        return DependencyHealth(
            status=DependencyHealthStatus.unavailable,
            latency_ms=None,
            message=str(exc) or exc.__class__.__name__,
        )


class HealthService:
    """Checks backing stores, broker, and optional dependencies."""

    def __init__(
        self,
        *,
        settings: Settings,
        engine: AsyncEngine,
        blob_store: BlobStore,
        queue: QueueBackend,
        vector_cleanup: VectorCleanupPort,
        embedding_provider: EmbeddingProvider | None = None,
        llm_provider: LLMProvider | None = None,
        reranker: RerankerProvider | None = None,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.blob_store = blob_store
        self.queue = queue
        self.vector_cleanup = vector_cleanup
        self.embedding_provider = embedding_provider
        self.llm_provider = llm_provider
        self.reranker = reranker

    async def check(self) -> tuple[HealthResponse, int]:
        timeout = self.settings.health_timeout_seconds

        async def _probe_qdrant() -> DependencyHealth:
            if self.vector_cleanup.is_enabled:
                return await _run_probe(self.vector_cleanup.health_check, timeout)
            return DependencyHealth(
                status=DependencyHealthStatus.disabled,
                latency_ms=None,
                message="Qdrant not configured (QDRANT_URL unset)",
            )

        async def _probe_embeddings() -> DependencyHealth:
            if self.embedding_provider is not None:
                return await _run_probe(self.embedding_provider.health_check, timeout)
            return DependencyHealth(
                status=DependencyHealthStatus.disabled,
                latency_ms=None,
                message="Embedding provider not configured (EMBEDDING_BASE_URL unset)",
            )

        async def _probe_llm() -> DependencyHealth:
            if self.llm_provider is not None:
                return await _run_probe(self.llm_provider.health_check, timeout)
            return DependencyHealth(
                status=DependencyHealthStatus.disabled,
                latency_ms=None,
                message="LLM provider not configured (LLM_BASE_URL unset)",
            )

        async def _probe_reranker() -> DependencyHealth:
            if self.reranker is None or not self.reranker.is_enabled:
                return DependencyHealth(
                    status=DependencyHealthStatus.disabled,
                    latency_ms=None,
                    message="Reranker disabled (using Qdrant RRF ranking)",
                )
            probed = await _run_probe(self.reranker.health_check, timeout)
            if probed.status == DependencyHealthStatus.unavailable:
                return DependencyHealth(
                    status=DependencyHealthStatus.degraded,
                    latency_ms=None,
                    message=probed.message,
                )
            return probed

        (
            postgres_health,
            redis_health,
            s3_health,
            qdrant_health,
            embeddings_health,
            llm_health,
            reranker_health,
        ) = await asyncio.gather(
            _run_probe(lambda: ping_database(self.engine), timeout),
            _run_probe(self.queue.health_check, timeout),
            _run_probe(self.blob_store.health_check, timeout),
            _probe_qdrant(),
            _probe_embeddings(),
            _probe_llm(),
            _probe_reranker(),
        )

        deps = HealthDependencies(
            postgres=postgres_health,
            redis=redis_health,
            s3=s3_health,
            qdrant=qdrant_health,
            llm=llm_health,
            embeddings=embeddings_health,
            reranker=reranker_health,
        )

        critical_deps = [postgres_health, redis_health, s3_health]
        if self.vector_cleanup.is_enabled:
            critical_deps.append(qdrant_health)
        if self.embedding_provider is not None:
            critical_deps.append(embeddings_health)
        if self.llm_provider is not None:
            critical_deps.append(llm_health)

        all_deps = [
            postgres_health,
            redis_health,
            s3_health,
            qdrant_health,
            deps.llm,
            deps.embeddings,
            deps.reranker,
        ]

        if any(d.status == DependencyHealthStatus.unavailable for d in critical_deps):
            overall = OverallHealthStatus.unhealthy
            http_status = 503
        elif any(
            d.status in {DependencyHealthStatus.degraded, DependencyHealthStatus.disabled}
            for d in all_deps
        ):
            overall = OverallHealthStatus.degraded
            http_status = 200
        else:
            overall = OverallHealthStatus.ok
            http_status = 200

        response = HealthResponse(
            status=overall,
            version=self.settings.app_version,
            timestamp=datetime.now(UTC),
            dependencies=deps,
        )
        return response, http_status
