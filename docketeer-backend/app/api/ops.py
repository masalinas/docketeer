"""Infrastructure-only operational endpoints excluded from the public OpenAPI contract."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.core.metrics import render_prometheus_metrics

ops_router = APIRouter(include_in_schema=False)


@ops_router.get("/healthz")
async def liveness_probe() -> JSONResponse:
    """Fast process liveness probe independent of downstream data stores."""
    return JSONResponse(status_code=200, content={"status": "ok"})


@ops_router.get("/metrics")
async def prometheus_metrics(request: Request) -> Response:
    """Prometheus text exposition scrape endpoint."""
    cfg = getattr(request.app.state, "settings", None)
    if cfg is not None and not cfg.metrics_enabled:
        return JSONResponse(status_code=404, content={"detail": "Metrics disabled"})
    payload, content_type = render_prometheus_metrics()
    return Response(content=payload, media_type=content_type)
