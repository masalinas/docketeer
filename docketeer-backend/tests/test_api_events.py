"""API tests for GET /api/v1/events SSE stream, replay, filtering, and heartbeats."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import uuid4

from app.models.common import DocumentStatus
from tests.conftest import TestAppBundle


async def test_events_unknown_collection_returns_404(app_bundle: TestAppBundle) -> None:
    resp = await app_bundle.client.get("/api/v1/events?collection_id=missing")
    assert resp.status_code == 404
    assert resp.json()["code"] == "COLLECTION_NOT_FOUND"


async def test_events_sse_headers_replay_and_heartbeat(app_bundle: TestAppBundle) -> None:
    col_resp = await app_bundle.client.post(
        "/api/v1/collections", json={"collection_id": "legal", "name": "Legal"}
    )
    assert col_resp.status_code == 201

    doc_id = uuid4()
    ev1 = await app_bundle.event_bus.publish_status_changed(
        document_id=doc_id,
        collection_id="legal",
        previous_status=None,
        status=DocumentStatus.queued,
    )
    ev2 = await app_bundle.event_bus.publish_status_changed(
        document_id=doc_id,
        collection_id="legal",
        previous_status=DocumentStatus.queued,
        status=DocumentStatus.parsing,
    )
    # Different collection event should be filtered out
    await app_bundle.event_bus.publish_status_changed(
        document_id=uuid4(),
        collection_id="default",
        previous_status=None,
        status=DocumentStatus.queued,
    )

    response_status: int | None = None
    response_headers: dict[str, str] = {}
    body_chunks: list[str] = []
    disconnect_event = asyncio.Event()

    async def receive() -> dict[str, Any]:
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal response_status
        if message["type"] == "http.response.start":
            response_status = int(message["status"])
            for k, v in message.get("headers", []):
                response_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif message["type"] == "http.response.body":
            chunk = message.get("body", b"").decode("utf-8")
            if chunk:
                body_chunks.append(chunk)
                joined = "".join(body_chunks)
                if "event: heartbeat" in joined and "event: document.status_changed" in joined:
                    disconnect_event.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/v1/events",
        "raw_path": b"/api/v1/events",
        "query_string": b"collection_id=legal",
        "headers": [(b"last-event-id", ev1.encode("utf-8"))],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
    }

    await asyncio.wait_for(app_bundle.app(scope, receive, send), timeout=5.0)

    assert response_status == 200
    assert "text/event-stream" in response_headers.get("content-type", "")
    assert response_headers.get("cache-control") == "no-cache"
    assert response_headers.get("x-accel-buffering") == "no"

    raw_stream = "".join(body_chunks).replace("\r\n", "\n")
    frames: list[dict[str, str]] = []
    for block in raw_stream.split("\n\n"):
        if not block.strip():
            continue
        frame: dict[str, str] = {}
        for line in block.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                frame[k.strip()] = v.strip()
        if frame:
            frames.append(frame)

    status_frames = [f for f in frames if f.get("event") == "document.status_changed"]
    hb_frames = [f for f in frames if f.get("event") == "heartbeat"]
    assert len(status_frames) == 1
    assert status_frames[0]["id"] == ev2
    data0 = json.loads(status_frames[0]["data"])
    assert data0["status"] == "parsing"
    assert data0["collection_id"] == "legal"

    assert len(hb_frames) >= 1
    hb_data = json.loads(hb_frames[0]["data"])
    assert "server_time_ms" in hb_data
