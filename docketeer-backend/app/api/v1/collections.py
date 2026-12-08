"""Collection endpoints: GET and POST /api/v1/collections."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.db.repositories import CollectionRepository
from app.models.collections import Collection, CollectionCreateRequest, CollectionListResponse
from app.models.common import Error

router = APIRouter(prefix="/collections", tags=["collections"])


@router.get(
    "",
    operation_id="listCollections",
    response_model=CollectionListResponse,
    responses={
        400: {"model": Error},
        500: {"model": Error},
    },
    summary="List all document collections",
)
async def list_collections(
    session: AsyncSession = Depends(get_db_session),
) -> CollectionListResponse:
    repo = CollectionRepository(session)
    await repo.ensure_default()
    items = await repo.list_all()
    return CollectionListResponse(items=items)


@router.post(
    "",
    operation_id="createCollection",
    status_code=status.HTTP_201_CREATED,
    response_model=Collection,
    responses={
        400: {"model": Error},
        409: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="Create a new document collection",
)
async def create_collection(
    payload: CollectionCreateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> Collection:
    repo = CollectionRepository(session)
    await repo.ensure_default()
    return await repo.create(
        name=payload.name,
        collection_id=payload.collection_id,
        description=payload.description,
    )
