"""Real-time Server-Sent Events endpoint: GET /api/v1/events."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse, ServerSentEvent

from app.api.deps import get_db_session, get_event_bus, get_settings
from app.core.config import Settings
from app.core.constants import COLLECTION_ID_PATTERN
from app.core.exceptions import CollectionNotFoundError
from app.db.repositories import CollectionRepository
from app.models.common import Error
from app.models.events import PipelineEvent
from app.ports.event_bus import EventBus

router = APIRouter(prefix="/events", tags=["events"])


@router.get(
    "",
    operation_id="streamPipelineEvents",
    response_class=EventSourceResponse,
    responses={
        200: {
            "description": "Active Server-Sent Events stream of ingestion pipeline updates.",
            "content": {"text/event-stream": {"schema": {"title": "PipelineEvent"}}},
            "model": PipelineEvent,
        },
        400: {"model": Error},
        404: {"model": Error},
        500: {"model": Error},
        503: {"model": Error},
    },
    summary="Stream real-time ingestion pipeline events via SSE",
)
async def stream_pipeline_events(
    collection_id: Annotated[str | None, Query(pattern=COLLECTION_ID_PATTERN)] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    session: AsyncSession = Depends(get_db_session),
    event_bus: EventBus = Depends(get_event_bus),
    settings: Settings = Depends(get_settings),
) -> EventSourceResponse:
    if collection_id is not None:
        col_repo = CollectionRepository(session)
        if not await col_repo.exists(collection_id):
            raise CollectionNotFoundError(
                f"Collection '{collection_id}' does not exist.",
                details={"collection_id": collection_id},
            )

    async def _event_generator() -> AsyncIterator[ServerSentEvent]:
        async for msg in event_bus.subscribe(
            collection_id=collection_id,
            last_event_id=last_event_id,
            heartbeat_seconds=settings.sse_heartbeat_seconds,
        ):
            yield ServerSentEvent(
                data=msg.data,
                event=msg.event,
                id=msg.event_id,
            )

    return EventSourceResponse(
        _event_generator(),
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
