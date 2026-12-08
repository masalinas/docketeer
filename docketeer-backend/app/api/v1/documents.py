"""Document endpoints: upload, list, get, status polling, and clean cross-store delete."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session, get_ingestion_service, get_settings
from app.core.config import Settings
from app.core.constants import COLLECTION_ID_PATTERN, DEFAULT_COLLECTION_ID
from app.core.exceptions import DocumentNotFoundError
from app.db.repositories import (
    DocumentRepository,
    document_to_detail,
    document_to_status,
)
from app.models.common import TERMINAL_DOCUMENT_STATUSES, DocumentStatus, Error
from app.models.documents import (
    DocumentDetail,
    DocumentListResponse,
    DocumentStatusResponse,
    DocumentUploadResponse,
)
from app.services.ingestion import IngestionService

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post(
    "",
    operation_id="uploadDocuments",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DocumentUploadResponse,
    responses={
        400: {"model": Error},
        404: {"model": Error},
        413: {"model": Error},
        415: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
        503: {"model": Error},
    },
    summary="Upload one or more documents for asynchronous RAG ingestion",
)
async def upload_documents(
    files: Annotated[list[UploadFile], File(description="One to ten supported document files.")],
    collection_id: Annotated[
        str,
        Form(pattern=COLLECTION_ID_PATTERN, description="Target collection identifier."),
    ] = DEFAULT_COLLECTION_ID,
    session: AsyncSession = Depends(get_db_session),
    ingestion: IngestionService = Depends(get_ingestion_service),
) -> DocumentUploadResponse:
    items = await ingestion.ingest_uploads(session, files=files, collection_id=collection_id)
    return DocumentUploadResponse(items=items)


@router.get(
    "",
    operation_id="listDocuments",
    response_model=DocumentListResponse,
    responses={
        400: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="List ingested documents with cursor pagination and filters",
)
async def list_documents(
    collection_id: Annotated[str | None, Query(pattern=COLLECTION_ID_PATTERN)] = None,
    doc_status: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
    session: AsyncSession = Depends(get_db_session),
) -> DocumentListResponse:
    repo = DocumentRepository(session)
    items, next_cursor, has_more = await repo.list_documents(
        collection_id=collection_id,
        status=doc_status,
        limit=limit,
        cursor=cursor,
    )
    return DocumentListResponse(items=items, next_cursor=next_cursor, has_more=has_more)


@router.get(
    "/{document_id}",
    operation_id="getDocument",
    response_model=DocumentDetail,
    responses={
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="Get full document metadata and ingestion diagnostics",
)
async def get_document(
    document_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> DocumentDetail:
    repo = DocumentRepository(session)
    doc = await repo.get_by_id(document_id)
    if doc is None:
        raise DocumentNotFoundError(
            f"Document '{document_id}' was not found.",
            details={"document_id": str(document_id)},
        )
    return document_to_detail(doc)


@router.get(
    "/{document_id}/status",
    operation_id="getDocumentStatus",
    response_model=DocumentStatusResponse,
    responses={
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
    },
    summary="Poll lightweight document ingestion status",
)
async def get_document_status(
    document_id: UUID,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> DocumentStatusResponse:
    repo = DocumentRepository(session)
    doc = await repo.get_by_id(document_id)
    if doc is None:
        raise DocumentNotFoundError(
            f"Document '{document_id}' was not found.",
            details={"document_id": str(document_id)},
        )
    status_model = document_to_status(doc)
    if status_model.status not in TERMINAL_DOCUMENT_STATUSES:
        response.headers["Retry-After"] = str(settings.poll_retry_after_seconds)
    return status_model


@router.delete(
    "/{document_id}",
    operation_id="deleteDocument",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"model": Error},
        422: {"model": Error},
        500: {"model": Error},
        503: {"model": Error},
    },
    summary="Delete a document cleanly across S3, PostgreSQL, and Qdrant",
)
async def delete_document(
    document_id: UUID,
    session: AsyncSession = Depends(get_db_session),
    ingestion: IngestionService = Depends(get_ingestion_service),
) -> Response:
    await ingestion.delete_document(session, document_id=document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
