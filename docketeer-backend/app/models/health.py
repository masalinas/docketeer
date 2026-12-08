"""System health models matching contracts/openapi.yaml."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class OverallHealthStatus(StrEnum):
    """Aggregate service health state."""

    ok = "ok"
    degraded = "degraded"
    unhealthy = "unhealthy"


class DependencyHealthStatus(StrEnum):
    """Status of an individual backing dependency."""

    ok = "ok"
    degraded = "degraded"
    unavailable = "unavailable"
    disabled = "disabled"


class DependencyHealth(BaseModel):
    """Diagnostic status for one platform dependency."""

    status: DependencyHealthStatus
    latency_ms: float | None = Field(default=None, ge=0)
    message: str | None = Field(default=None)


class HealthDependencies(BaseModel):
    """All seven platform dependencies reported by GET /api/v1/health."""

    postgres: DependencyHealth
    redis: DependencyHealth
    s3: DependencyHealth
    qdrant: DependencyHealth
    llm: DependencyHealth
    embeddings: DependencyHealth
    reranker: DependencyHealth


class HealthResponse(BaseModel):
    """System liveness and per-dependency readiness report."""

    status: OverallHealthStatus
    version: str
    timestamp: datetime
    dependencies: HealthDependencies
