"""Reusable horizontally scalable Redis Streams consumer-group worker runtime."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError

from app.core.logging import logger


def decode_str(value: str | bytes) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def normalize_fields(fields: dict[Any, Any]) -> dict[str, str]:
    return {decode_str(k): decode_str(v) for k, v in fields.items()}


def generate_consumer_name(prefix: str = "worker") -> str:
    host = socket.gethostname()
    pid = os.getpid()
    return f"{prefix}-{host}-{pid}-{uuid4().hex[:8]}"


@dataclass(frozen=True)
class StreamWorkerConfig:
    """Configuration for a Redis Streams consumer-group worker."""

    stream_name: str
    dead_letter_stream: str
    group_name: str
    lock_prefix: str
    concurrency: int = 1
    batch_size: int = 4
    block_ms: int = 2000
    claim_idle_ms: int = 60_000
    autoclaim_interval_seconds: float = 15.0
    max_attempts: int = 3
    lock_ttl_seconds: int = 30
    heartbeat_file: str | None = None
    heartbeat_interval_seconds: float = 5.0
    shutdown_grace_seconds: float = 45.0


@dataclass(frozen=True)
class StreamMessage:
    """Normalized Redis Stream message delivered to a processor."""

    msg_id: str
    fields: dict[str, str]
    delivery_count: int
    consumer_name: str


MessageHandler = Callable[[StreamMessage], Awaitable[None]]


class DocumentLockLease:
    """Distributed per-document Redis lock with background TTL and PEL idle renewal."""

    def __init__(
        self,
        *,
        redis: Redis,
        lock_key: str,
        consumer_name: str,
        stream_name: str,
        group_name: str,
        msg_id: str,
        ttl_seconds: int = 30,
        renewal_interval_seconds: float | None = None,
    ) -> None:
        self.redis = redis
        self.lock_key = lock_key
        self.consumer_name = consumer_name
        self.stream_name = stream_name
        self.group_name = group_name
        self.msg_id = msg_id
        self.ttl_seconds = ttl_seconds
        self.renewal_interval = (
            renewal_interval_seconds
            if renewal_interval_seconds is not None
            else max(1.0, min(10.0, ttl_seconds / 3.0))
        )
        self.acquired: bool = False
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def __aenter__(self) -> DocumentLockLease:
        result = await self.redis.set(
            self.lock_key,
            self.consumer_name,
            nx=True,
            ex=self.ttl_seconds,
        )
        self.acquired = bool(result)
        if self.acquired:
            self._task = asyncio.create_task(self._renew_loop())
        return self

    async def __aexit__(self, *_: object) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self.acquired:
            try:
                current = await self.redis.get(self.lock_key)
                if current is not None and decode_str(current) == self.consumer_name:
                    await self.redis.delete(self.lock_key)
            except Exception as exc:
                logger.warning("lock_release_failed", lock_key=self.lock_key, error=str(exc))

    async def _renew_loop(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.renewal_interval)
                    break
                except TimeoutError:
                    pass
                try:
                    current = await self.redis.get(self.lock_key)
                    if current is not None and decode_str(current) == self.consumer_name:
                        await self.redis.expire(self.lock_key, self.ttl_seconds)
                except Exception as exc:
                    logger.warning("lock_renew_failed", lock_key=self.lock_key, error=str(exc))
                try:
                    await self.redis.xclaim(
                        self.stream_name,
                        self.group_name,
                        self.consumer_name,
                        min_idle_time=0,
                        message_ids=[self.msg_id],
                        justid=True,
                    )
                except Exception as exc:
                    logger.debug("pel_idle_reset_failed", msg_id=self.msg_id, error=str(exc))
        except asyncio.CancelledError:
            pass


class StreamWorker:
    """Horizontally scalable Redis Streams consumer-group runner."""

    def __init__(
        self,
        *,
        redis: Redis,
        config: StreamWorkerConfig,
        handler: MessageHandler,
        consumer_name: str | None = None,
    ) -> None:
        self.redis = redis
        self.config = config
        self.handler = handler
        self.consumer_name = consumer_name or generate_consumer_name(config.group_name)
        self._semaphore = asyncio.Semaphore(config.concurrency)
        self._in_flight: set[asyncio.Task[None]] = set()

    async def ensure_group(self) -> None:
        """Create the consumer group and stream idempotently."""
        try:
            await self.redis.xgroup_create(
                name=self.config.stream_name,
                groupname=self.config.group_name,
                id="0",
                mkstream=True,
            )
            logger.info(
                "consumer_group_created",
                stream=self.config.stream_name,
                group=self.config.group_name,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _get_delivery_count(self, msg_id: str) -> int:
        try:
            pending = await self.redis.xpending_range(
                name=self.config.stream_name,
                groupname=self.config.group_name,
                min=msg_id,
                max=msg_id,
                count=1,
            )
            if pending:
                entry = pending[0]
                if isinstance(entry, dict):
                    return max(1, int(entry.get("times_delivered", 1)))
        except Exception:
            pass
        return 1

    def _spawn_message_task(self, message: StreamMessage) -> asyncio.Task[None]:
        async def _guarded() -> None:
            async with self._semaphore:
                try:
                    await self.handler(message)
                except Exception as exc:
                    logger.exception(
                        "worker_handler_unhandled_error",
                        consumer=self.consumer_name,
                        msg_id=message.msg_id,
                        error=str(exc),
                    )

        task = asyncio.create_task(_guarded())
        self._in_flight.add(task)
        task.add_done_callback(self._in_flight.discard)
        return task

    async def read_once(self) -> int:
        """Read up to batch_size new messages via XREADGROUP and dispatch them."""
        response: Any = await self.redis.xreadgroup(
            groupname=self.config.group_name,
            consumername=self.consumer_name,
            streams={self.config.stream_name: ">"},
            count=self.config.batch_size,
            block=self.config.block_ms,
        )
        dispatched = 0
        for _stream, entries in response or []:
            for raw_msg_id, raw_fields in entries:
                msg_id = decode_str(raw_msg_id)
                delivery_count = await self._get_delivery_count(msg_id)
                msg = StreamMessage(
                    msg_id=msg_id,
                    fields=normalize_fields(raw_fields),
                    delivery_count=delivery_count,
                    consumer_name=self.consumer_name,
                )
                self._spawn_message_task(msg)
                dispatched += 1
        return dispatched

    async def reclaim_orphans_once(self) -> int:
        """Reclaim idle pending messages via XAUTOCLAIM and dispatch them."""
        claimed_raw = await self.redis.xautoclaim(
            name=self.config.stream_name,
            groupname=self.config.group_name,
            consumername=self.consumer_name,
            min_idle_time=self.config.claim_idle_ms,
            start_id="0-0",
            count=self.config.batch_size,
        )
        entries = (
            claimed_raw[1]
            if isinstance(claimed_raw, (list, tuple)) and len(claimed_raw) >= 2
            else []
        )
        reclaimed = 0
        for raw_msg_id, raw_fields in entries:
            if raw_fields is None:
                continue
            msg_id = decode_str(raw_msg_id)
            delivery_count = await self._get_delivery_count(msg_id)
            msg = StreamMessage(
                msg_id=msg_id,
                fields=normalize_fields(raw_fields),
                delivery_count=delivery_count,
                consumer_name=self.consumer_name,
            )
            self._spawn_message_task(msg)
            reclaimed += 1
        return reclaimed

    def write_heartbeat(self) -> None:
        """Update local liveness heartbeat file for container healthchecks."""
        if not self.config.heartbeat_file:
            return
        path = Path(self.config.heartbeat_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{time.time():.3f}\n", encoding="utf-8")

    async def wait_in_flight(self, timeout: float | None = None) -> None:
        """Wait for currently scheduled in-flight message tasks to complete."""
        if not self._in_flight:
            return
        tasks = list(self._in_flight)
        if timeout is None:
            await asyncio.gather(*tasks, return_exceptions=True)
        else:
            _, pending = await asyncio.wait(tasks, timeout=timeout)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    async def run(self, stop_event: asyncio.Event) -> None:
        """Main worker loop with reconnect backoff, XAUTOCLAIM, heartbeat, and graceful drain."""
        await self.ensure_group()
        self.write_heartbeat()
        logger.info(
            "stream_worker_started",
            consumer=self.consumer_name,
            stream=self.config.stream_name,
            group=self.config.group_name,
            concurrency=self.config.concurrency,
        )

        async def _heartbeat_loop() -> None:
            while not stop_event.is_set():
                self.write_heartbeat()
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=self.config.heartbeat_interval_seconds
                    )
                except TimeoutError:
                    pass

        async def _autoclaim_loop() -> None:
            while not stop_event.is_set():
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=self.config.autoclaim_interval_seconds
                    )
                    break
                except TimeoutError:
                    pass
                try:
                    reclaimed = await self.reclaim_orphans_once()
                    if reclaimed:
                        logger.info(
                            "orphan_messages_reclaimed",
                            consumer=self.consumer_name,
                            count=reclaimed,
                        )
                except Exception as exc:
                    logger.warning("autoclaim_error", consumer=self.consumer_name, error=str(exc))

        hb_task = asyncio.create_task(_heartbeat_loop())
        claim_task = asyncio.create_task(_autoclaim_loop())
        backoff = 0.5

        try:
            while not stop_event.is_set():
                try:
                    await self.read_once()
                    backoff = 0.5
                except (RedisError, ConnectionError, OSError) as exc:
                    if stop_event.is_set():
                        break
                    logger.warning(
                        "redis_read_error_retrying",
                        consumer=self.consumer_name,
                        backoff_seconds=backoff,
                        error=str(exc),
                    )
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                    except TimeoutError:
                        pass
                    backoff = min(10.0, backoff * 2)
        finally:
            hb_task.cancel()
            claim_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.gather(hb_task, claim_task, return_exceptions=True)
            logger.info(
                "stream_worker_draining",
                consumer=self.consumer_name,
                in_flight=len(self._in_flight),
            )
            await self.wait_in_flight(timeout=self.config.shutdown_grace_seconds)
            logger.info("stream_worker_stopped", consumer=self.consumer_name)

    async def run_with_signals(self) -> None:
        """Install SIGTERM/SIGINT handlers and run until signalled."""
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()

        def _trigger_stop() -> None:
            logger.info("shutdown_signal_received", consumer=self.consumer_name)
            stop_event.set()

        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, _trigger_stop)

        await self.run(stop_event)
