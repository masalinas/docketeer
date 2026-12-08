"""Live RAG query endpoint: POST /api/v1/query (JSON sync & SSE streaming)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.api.deps import get_db_session, get_rag_query_service
from app.models.common import Error
from app.models.query import QueryRequest, QueryResponse, QueryStreamEvent
from app.services.rag_query import RagQueryService

router = APIRouter(prefix="/query", tags=["query"])


@router.post(
    "",
    operation_id="executeRagQuery",
    response_model=QueryResponse,
    responses={
        200: {
            "description": "Grounded RAG answer returned as JSON or SSE stream.",
            "model": QueryResponse,
            "content": {
                "application/json": {},
                "text/event-stream": {},
            },
        },
        400: {"model": Error},
        404: {"model": Error},
        422: {"model": Error},
        429: {"model": Error},
        500: {"model": Error},
        503: {"model": Error},
    },
    summary="Execute a RAG query with hybrid retrieval, reranking, and citations",
)
async def execute_rag_query(
    payload: QueryRequest,
    session: AsyncSession = Depends(get_db_session),
    query_service: RagQueryService = Depends(get_rag_query_service),
) -> QueryResponse | Response:
    _ = QueryStreamEvent
    if not payload.stream:
        return await query_service.execute_sync(session, payload)

    prepared = await query_service.prepare_query(session, payload)
    return EventSourceResponse(
        query_service.stream_events(prepared),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
