"""System health endpoint: GET /api/v1/health."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from app.api.deps import get_health_service
from app.models.common import Error
from app.models.health import HealthResponse
from app.services.health import HealthService

router = APIRouter(prefix="/health", tags=["system"])


@router.get(
    "",
    operation_id="getHealth",
    response_model=HealthResponse,
    responses={
        400: {"model": Error},
        500: {"model": Error},
        503: {"model": HealthResponse},
    },
    summary="System liveness and per-dependency health check",
)
async def get_health(
    response: Response,
    health_service: HealthService = Depends(get_health_service),
) -> HealthResponse:
    health, http_status = await health_service.check()
    response.status_code = http_status
    return health
