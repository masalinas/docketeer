"""Persistent chat endpoints: GET/POST /api/v1/chats and GET/PATCH/DELETE /api/v1/chats/{chat_id}."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.core.constants import COLLECTION_ID_PATTERN, DEFAULT_COLLECTION_ID
from app.core.exceptions import ChatNotFoundError, CollectionNotFoundError
from app.db.repositories import ChatRepository, CollectionRepository
from app.models.chats import (
    ChatCreateRequest,
    ChatDetail,
    ChatListResponse,
    ChatRenameRequest,
    ChatSummary,
)
from app.models.common import Error

router = APIRouter(prefix="/chats", tags=["chats"])


@router.get(
    "",
    operation_id="listChats",
    response_model=ChatListResponse,
    responses={
        400: {"model": Error},
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="List persisted chats for a collection",
)
async def list_chats(
    collection_id: str = Query(default=DEFAULT_COLLECTION_ID, pattern=COLLECTION_ID_PATTERN),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
) -> ChatListResponse:
    col_repo = CollectionRepository(session)
    await col_repo.ensure_default()
    if not await col_repo.exists(collection_id):
        raise CollectionNotFoundError(
            f"Collection '{collection_id}' does not exist.",
            details={"collection_id": collection_id},
        )
    items = await ChatRepository(session).list_by_collection(
        collection_id=collection_id,
        limit=limit,
    )
    return ChatListResponse(items=items)


@router.post(
    "",
    operation_id="createChat",
    status_code=status.HTTP_201_CREATED,
    response_model=ChatSummary,
    responses={
        400: {"model": Error},
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="Create a new persisted chat in a collection",
)
async def create_chat(
    payload: ChatCreateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ChatSummary:
    col_repo = CollectionRepository(session)
    await col_repo.ensure_default()
    if not await col_repo.exists(payload.collection_id):
        raise CollectionNotFoundError(
            f"Collection '{payload.collection_id}' does not exist.",
            details={"collection_id": payload.collection_id},
        )
    return await ChatRepository(session).create(
        collection_id=payload.collection_id,
        title=payload.title,
    )


@router.get(
    "/{chat_id}",
    operation_id="getChat",
    response_model=ChatDetail,
    responses={
        400: {"model": Error},
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="Retrieve a persisted chat and its full ordered message thread",
)
async def get_chat(
    chat_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> ChatDetail:
    detail = await ChatRepository(session).get_detail(chat_id)
    if detail is None:
        raise ChatNotFoundError(
            f"Chat '{chat_id}' was not found.",
            details={"chat_id": str(chat_id)},
        )
    return detail


@router.patch(
    "/{chat_id}",
    operation_id="renameChat",
    response_model=ChatSummary,
    responses={
        400: {"model": Error},
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="Rename an existing persisted chat",
)
async def rename_chat(
    chat_id: UUID,
    payload: ChatRenameRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ChatSummary:
    updated = await ChatRepository(session).rename(chat_id, title=payload.title)
    if updated is None:
        raise ChatNotFoundError(
            f"Chat '{chat_id}' was not found.",
            details={"chat_id": str(chat_id)},
        )
    return updated


@router.delete(
    "/{chat_id}",
    operation_id="deleteChat",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"model": Error},
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="Delete a persisted chat and all its messages",
)
async def delete_chat(
    chat_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    deleted = await ChatRepository(session).delete(chat_id)
    if not deleted:
        raise ChatNotFoundError(
            f"Chat '{chat_id}' was not found.",
            details={"chat_id": str(chat_id)},
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
