"""Pure ASGI observability, correlation ID, and defensive security headers middleware."""

from __future__ import annotations

import re
import time
from uuid import uuid4

import structlog
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.constants import API_V1_PREFIX
from app.core.logging import logger
from app.core.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    RAG_QUERIES_TOTAL,
    RAG_QUERY_DURATION_SECONDS,
    SSE_ACTIVE_CONNECTIONS,
)

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
)

QUIET_PATHS: frozenset[str] = frozenset({"/healthz", "/metrics"})


def sanitize_request_id(raw_value: str | None) -> str:
    """Return caller request ID when safe and bounded, else generate a new UUID hex."""
    if raw_value is not None:
        candidate = raw_value.strip()
        if REQUEST_ID_PATTERN.fullmatch(candidate):
            return candidate
    return uuid4().hex


def _extract_header(scope: Scope, name: bytes) -> str | None:
    target = name.lower()
    for raw_key, raw_val in scope.get("headers", ()):
        if raw_key.lower() == target:
            try:
                return raw_val.decode("latin-1")
            except UnicodeDecodeError:
                return None
    return None


def _resolve_route_label(scope: Scope) -> str:
    raw_path = str(scope.get("path", "") or "")
    route = scope.get("route")
    route_path = getattr(route, "path", None)
    if isinstance(route_path, str) and route_path:
        root_path = str(scope.get("root_path", "") or "").rstrip("/")
        if root_path and not route_path.startswith(root_path):
            return f"{root_path}{route_path}"
        if raw_path.startswith(API_V1_PREFIX) and not route_path.startswith(API_V1_PREFIX):
            return f"{API_V1_PREFIX}{route_path}"
        return route_path
    if raw_path in QUIET_PATHS:
        return raw_path
    return "unmatched"


class RequestObservabilityMiddleware:
    """Pure ASGI middleware for X-Request-ID, structlog binding, security headers, and metrics.

    Implemented directly over ASGI (instead of Starlette's BaseHTTPMiddleware) so long-lived
    SSE responses stream without buffering or premature disconnect issues.
    """

    def __init__(self, app: ASGIApp, *, security_headers_enabled: bool = True) -> None:
        self.app = app
        self.security_headers_enabled = security_headers_enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        request_id = sanitize_request_id(_extract_header(scope, b"x-request-id"))
        start_time = time.perf_counter()

        status_code = 500
        is_sse_response = False
        sse_label: str | None = None
        captured_route: str | None = None

        structlog.contextvars.bind_contextvars(request_id=request_id)

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, is_sse_response, sse_label, captured_route
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                captured_route = _resolve_route_label(scope)
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id

                if self.security_headers_enabled:
                    for hdr_name, hdr_value in SECURITY_HEADERS:
                        if hdr_name not in headers:
                            headers[hdr_name] = hdr_value
                    if path.startswith("/api/") and "Cache-Control" not in headers:
                        headers["Cache-Control"] = "no-store"

                content_type = headers.get("content-type", "")
                if "text/event-stream" in content_type.lower():
                    is_sse_response = True
                    sse_label = captured_route
                    SSE_ACTIVE_CONNECTIONS.labels(endpoint=sse_label).inc()

            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_s = max(0.0, time.perf_counter() - start_time)
            route_label = captured_route or _resolve_route_label(scope)

            if is_sse_response and sse_label is not None:
                SSE_ACTIVE_CONNECTIONS.labels(endpoint=sse_label).dec()

            HTTP_REQUESTS_TOTAL.labels(
                method=method,
                route=route_label,
                status_code=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=method,
                route=route_label,
            ).observe(duration_s)

            if method == "POST" and route_label == "/api/v1/query":
                mode = "stream" if is_sse_response else "sync"
                status_label = "ok" if 200 <= status_code < 400 else str(status_code)
                RAG_QUERIES_TOTAL.labels(mode=mode, status=status_label).inc()
                RAG_QUERY_DURATION_SECONDS.labels(mode=mode).observe(duration_s)

            log_fn = logger.debug if path in QUIET_PATHS else logger.info
            log_fn(
                "http_request_completed",
                method=method,
                path=path,
                route=route_label,
                status_code=status_code,
                duration_ms=round(duration_s * 1000.0, 2),
            )
            structlog.contextvars.unbind_contextvars("request_id")
