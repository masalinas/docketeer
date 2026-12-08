"""Pure ASGI distributed Redis/Valkey fixed-window rate limiting middleware."""

from __future__ import annotations

import json
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import logger
from app.core.metrics import RATE_LIMIT_REJECTED_TOTAL
from app.models.common import Error, ErrorCode


def _extract_client_key(scope: Scope, *, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        for raw_key, raw_val in scope.get("headers", ()):
            if raw_key.lower() == b"x-forwarded-for":
                try:
                    forwarded = raw_val.decode("latin-1")
                except UnicodeDecodeError:
                    break
                first_ip = forwarded.split(",", 1)[0].strip()
                if first_ip:
                    return first_ip
                break

    client = scope.get("client")
    if client and len(client) >= 1 and client[0]:
        return str(client[0])
    return "unknown"


class RateLimitMiddleware:
    """Fixed-window per-client rate limiter backed by Valkey/Redis for write/query routes."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        window_seconds: int = 60,
        upload_limit: int = 30,
        query_limit: int = 60,
        trust_proxy_headers: bool = False,
        fail_open: bool = True,
    ) -> None:
        self.app = app
        self.window_seconds = max(1, window_seconds)
        self.upload_limit = max(1, upload_limit)
        self.query_limit = max(1, query_limit)
        self.trust_proxy_headers = trust_proxy_headers
        self.fail_open = fail_open

    def _match_bucket(self, method: str, path: str) -> tuple[str, int] | None:
        if method != "POST":
            return None
        normalized = path.rstrip("/")
        if normalized == "/api/v1/documents":
            return ("upload", self.upload_limit)
        if normalized == "/api/v1/query":
            return ("query", self.query_limit)
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        matched = self._match_bucket(method, path)
        if matched is None:
            await self.app(scope, receive, send)
            return

        bucket, limit = matched
        fastapi_app = scope.get("app")
        redis_client: Redis | None = (
            getattr(getattr(fastapi_app, "state", None), "redis_client", None)
            if fastapi_app is not None
            else None
        )
        if redis_client is None:
            if self.fail_open:
                await self.app(scope, receive, send)
                return
            await self._send_json_error(
                send,
                status_code=503,
                error=Error(
                    code=ErrorCode.INTERNAL_ERROR,
                    message="Rate limiter backend is unavailable.",
                ),
            )
            return

        client_key = _extract_client_key(scope, trust_proxy_headers=self.trust_proxy_headers)
        now = int(time.time())
        window_id = now // self.window_seconds
        reset_epoch = (window_id + 1) * self.window_seconds
        retry_after = max(1, reset_epoch - now)
        redis_key = f"ratelimit:{bucket}:{client_key}:{window_id}"

        try:
            count = int(await redis_client.incr(redis_key))
            if count == 1:
                await redis_client.expire(redis_key, self.window_seconds + 5)
        except (RedisError, OSError, RuntimeError) as exc:
            logger.warning(
                "rate_limit_redis_error",
                bucket=bucket,
                fail_open=self.fail_open,
                error=str(exc),
            )
            if self.fail_open:
                await self.app(scope, receive, send)
                return
            await self._send_json_error(
                send,
                status_code=503,
                error=Error(
                    code=ErrorCode.INTERNAL_ERROR,
                    message="Rate limiter backend temporarily unavailable.",
                ),
            )
            return

        if count > limit:
            RATE_LIMIT_REJECTED_TOTAL.labels(bucket=bucket).inc()
            err = Error(
                code=ErrorCode.RATE_LIMITED,
                message=f"Rate limit exceeded for {bucket} endpoint. Retry after {retry_after}s.",
                details={
                    "bucket": bucket,
                    "limit": limit,
                    "window_seconds": self.window_seconds,
                },
            )
            await self._send_json_error(
                send,
                status_code=429,
                error=err,
                extra_headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(reset_epoch),
                },
            )
            return

        remaining = max(0, limit - count)
        rate_headers = (
            ("X-RateLimit-Limit", str(limit)),
            ("X-RateLimit-Remaining", str(remaining)),
            ("X-RateLimit-Reset", str(reset_epoch)),
        )

        async def send_with_rate_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in rate_headers:
                    headers[key] = value
            await send(message)

        await self.app(scope, receive, send_with_rate_headers)

    @staticmethod
    async def _send_json_error(
        send: Send,
        *,
        status_code: int,
        error: Error,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(error.model_dump(mode="json")).encode("utf-8")
        headers: list[tuple[bytes, bytes]] = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        if extra_headers:
            for key, value in extra_headers.items():
                headers.append((key.lower().encode("ascii"), value.encode("ascii")))
        await send({"type": "http.response.start", "status": status_code, "headers": headers})
        await send({"type": "http.response.body", "body": body, "more_body": False})
