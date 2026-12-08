"""Valkey / Redis Pub/Sub + capped replay stream EventBus adapter."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis

from app.core import constants
from app.models.common import DocumentStatus, Error
from app.models.events import (
    DocumentProgressEvent,
    DocumentStatusChangedEvent,
    HeartbeatEvent,
)
from app.ports.event_bus import SSEMessage


def _decode_str(value: str | bytes) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def _increment_stream_id(stream_id: str) -> str:
    """Return exclusive lower bound for Redis XRANGE replay (`(id` or incremented seq)."""
    if "-" in stream_id:
        ms_part, seq_part = stream_id.split("-", 1)
        if ms_part.isdigit() and seq_part.isdigit():
            return f"{ms_part}-{int(seq_part) + 1}"
    return f"({stream_id}"


class RedisEventBus:
    """Pub/Sub fan-out + bounded Redis Stream history for Last-Event-ID SSE replay."""

    def __init__(self, redis: Redis, *, history_maxlen: int = 1000) -> None:
        self.redis = redis
        self.history_maxlen = history_maxlen

    async def publish_status_changed(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus | None,
        status: DocumentStatus,
        error: Error | None = None,
    ) -> str:
        now = datetime.now(UTC)
        placeholder = DocumentStatusChangedEvent(
            event_id="pending",
            timestamp=now,
            document_id=document_id,
            collection_id=collection_id,
            previous_status=previous_status,
            status=status,
            error=error,
        )
        return await self._record_and_publish(
            event_name=placeholder.event,
            collection_id=collection_id,
            payload_dict=placeholder.model_dump(mode="json"),
        )

    async def publish_progress(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        stage: DocumentStatus,
        processed_units: int,
        total_units: int,
    ) -> str:
        now = datetime.now(UTC)
        percent = round(min(100.0, max(0.0, (processed_units / total_units) * 100.0)), 1)
        placeholder = DocumentProgressEvent(
            event_id="pending",
            timestamp=now,
            document_id=document_id,
            collection_id=collection_id,
            stage=stage,
            processed_units=processed_units,
            total_units=total_units,
            percent=percent,
        )
        return await self._record_and_publish(
            event_name=placeholder.event,
            collection_id=collection_id,
            payload_dict=placeholder.model_dump(mode="json"),
        )

    async def _record_and_publish(
        self,
        *,
        event_name: str,
        collection_id: str,
        payload_dict: dict[str, object],
    ) -> str:
        raw_id = await self.redis.xadd(
            constants.STREAM_EVENTS_HISTORY,
            {
                "event": event_name,
                "collection_id": collection_id,
                "payload": json.dumps(payload_dict, separators=(",", ":")),
            },
            maxlen=self.history_maxlen,
            approximate=True,
        )
        event_id = _decode_str(raw_id)
        payload_dict["event_id"] = event_id
        serialized = json.dumps(payload_dict, separators=(",", ":"))
        await self.redis.publish(
            constants.CHANNEL_PIPELINE_EVENTS,
            json.dumps(
                {
                    "event": event_name,
                    "event_id": event_id,
                    "collection_id": collection_id,
                    "data": serialized,
                },
                separators=(",", ":"),
            ),
        )
        return event_id

    async def subscribe(
        self,
        *,
        collection_id: str | None = None,
        last_event_id: str | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[SSEMessage]:
        pubsub = self.redis.pubsub()
        await pubsub.subscribe(constants.CHANNEL_PIPELINE_EVENTS)
        seen_ids: set[str] = set()

        try:
            # Best-effort replay for reconnecting clients
            if last_event_id:
                start_id = _increment_stream_id(last_event_id)
                entries = await self.redis.xrange(
                    constants.STREAM_EVENTS_HISTORY, min=start_id, max="+"
                )
                for raw_entry_id, fields in entries or []:
                    if raw_entry_id is None or not fields:
                        continue
                    entry_id = _decode_str(raw_entry_id)
                    if entry_id == last_event_id:
                        continue
                    decoded_fields = {_decode_str(k): _decode_str(v) for k, v in fields.items()}
                    ev_collection = decoded_fields.get("collection_id")
                    if collection_id is not None and ev_collection != collection_id:
                        continue
                    payload = json.loads(decoded_fields["payload"])
                    payload["event_id"] = entry_id
                    seen_ids.add(entry_id)
                    yield SSEMessage(
                        event=decoded_fields["event"],
                        event_id=entry_id,
                        data=json.dumps(payload, separators=(",", ":")),
                    )

            # Live Pub/Sub delivery with periodic keepalive heartbeats
            loop = asyncio.get_running_loop()
            last_emit = loop.time()

            while True:
                remaining = max(0.05, heartbeat_seconds - (loop.time() - last_emit))
                msg = await pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=min(remaining, 0.25),
                )
                if msg is not None and msg.get("type") == "message":
                    raw_data = _decode_str(msg["data"])
                    envelope = json.loads(raw_data)
                    ev_id = str(envelope["event_id"])
                    if ev_id in seen_ids:
                        continue
                    if collection_id is not None and envelope.get("collection_id") != collection_id:
                        continue
                    seen_ids.add(ev_id)
                    last_emit = loop.time()
                    yield SSEMessage(
                        event=str(envelope["event"]),
                        event_id=ev_id,
                        data=str(envelope["data"]),
                    )
                    continue

                if loop.time() - last_emit >= heartbeat_seconds:
                    now = datetime.now(UTC)
                    hb = HeartbeatEvent(
                        timestamp=now,
                        server_time_ms=int(now.timestamp() * 1000),
                    )
                    last_emit = loop.time()
                    yield SSEMessage(
                        event=hb.event,
                        event_id=None,
                        data=hb.model_dump_json(),
                    )
                else:
                    await asyncio.sleep(0.02)
        finally:
            await pubsub.unsubscribe(constants.CHANNEL_PIPELINE_EVENTS)
            await pubsub.aclose()
