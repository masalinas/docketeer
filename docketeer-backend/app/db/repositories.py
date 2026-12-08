"""Async repositories for collections and documents with keyset cursor pagination."""

from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import (
    COLLECTION_ID_REGEX,
    DEFAULT_COLLECTION_DESCRIPTION,
    DEFAULT_COLLECTION_ID,
    DEFAULT_COLLECTION_NAME,
)
from app.core.exceptions import (
    CollectionAlreadyExistsError,
    InvalidCursorError,
    ValidationDomainError,
)
from app.db.models import CollectionORM, DocumentORM, utc_now
from app.models.collections import Collection
from app.models.common import DocumentStatus, Error
from app.models.documents import (
    DocumentDetail,
    DocumentListItem,
    DocumentStatusResponse,
)


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes (e.g. from SQLite) to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def slugify_collection_name(name: str) -> str:
    """Derive a valid collection_id slug from a human-readable name."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.strip().lower()).strip("-_")
    slug = slug[:63].rstrip("-_")
    if not slug or not COLLECTION_ID_REGEX.match(slug):
        raise ValidationDomainError(
            "Could not derive a valid collection_id from the provided name.",
            details={"name": name},
        )
    return slug


def encode_cursor(created_at: datetime, document_id: UUID) -> str:
    """Encode keyset pagination cursor as opaque URL-safe base64 JSON."""
    payload = {
        "ts": _ensure_utc(created_at).isoformat(),
        "id": str(document_id),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode opaque keyset cursor or raise InvalidCursorError."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        data = json.loads(decoded)
        if not isinstance(data, dict) or "ts" not in data or "id" not in data:
            raise ValueError("Missing cursor keys")
        ts = _ensure_utc(datetime.fromisoformat(str(data["ts"])))
        doc_id = UUID(str(data["id"]))
        return ts, doc_id
    except Exception as exc:
        raise InvalidCursorError(
            "The supplied pagination cursor is malformed or invalid.",
            details={"cursor": cursor},
        ) from exc


def document_to_list_item(row: DocumentORM) -> DocumentListItem:
    return DocumentListItem(
        document_id=row.id,
        collection_id=row.collection_id,
        filename=row.filename,
        content_type=row.content_type,
        file_size_bytes=row.file_size_bytes,
        status=DocumentStatus(row.status),
        page_count=row.page_count,
        chunk_count=row.chunk_count,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


def document_to_detail(row: DocumentORM) -> DocumentDetail:
    error_model = Error.model_validate(row.error_json) if row.error_json else None
    return DocumentDetail(
        document_id=row.id,
        collection_id=row.collection_id,
        filename=row.filename,
        content_type=row.content_type,
        file_size_bytes=row.file_size_bytes,
        sha256=row.sha256,
        status=DocumentStatus(row.status),
        page_count=row.page_count,
        chunk_count=row.chunk_count,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
        completed_at=_ensure_utc(row.completed_at) if row.completed_at else None,
        error=error_model,
    )


def document_to_status(row: DocumentORM) -> DocumentStatusResponse:
    error_model = Error.model_validate(row.error_json) if row.error_json else None
    return DocumentStatusResponse(
        document_id=row.id,
        status=DocumentStatus(row.status),
        progress=row.progress,
        updated_at=_ensure_utc(row.updated_at),
        error=error_model,
    )


class CollectionRepository:
    """Data access layer for document collections."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_default(self) -> CollectionORM:
        """Ensure the built-in default collection exists idempotently."""
        existing = await self.session.get(CollectionORM, DEFAULT_COLLECTION_ID)
        if existing is not None:
            return existing
        default_col = CollectionORM(
            collection_id=DEFAULT_COLLECTION_ID,
            name=DEFAULT_COLLECTION_NAME,
            description=DEFAULT_COLLECTION_DESCRIPTION,
            created_at=utc_now(),
        )
        self.session.add(default_col)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            existing = await self.session.get(CollectionORM, DEFAULT_COLLECTION_ID)
            assert existing is not None
            return existing
        await self.session.refresh(default_col)
        return default_col

    async def exists(self, collection_id: str) -> bool:
        stmt = select(CollectionORM.collection_id).where(
            CollectionORM.collection_id == collection_id
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def list_all(self) -> list[Collection]:
        stmt = (
            select(
                CollectionORM,
                func.count(DocumentORM.id).label("doc_count"),
            )
            .outerjoin(DocumentORM, DocumentORM.collection_id == CollectionORM.collection_id)
            .group_by(CollectionORM.collection_id)
            .order_by(CollectionORM.created_at.asc(), CollectionORM.collection_id.asc())
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            Collection(
                collection_id=col.collection_id,
                name=col.name,
                description=col.description,
                document_count=int(doc_count),
                created_at=_ensure_utc(col.created_at),
            )
            for col, doc_count in rows
        ]

    async def create(
        self,
        *,
        name: str,
        collection_id: str | None = None,
        description: str | None = None,
    ) -> Collection:
        resolved_id = collection_id or slugify_collection_name(name)
        if not COLLECTION_ID_REGEX.match(resolved_id):
            raise ValidationDomainError(
                f"Invalid collection_id '{resolved_id}'.",
                details={"collection_id": resolved_id},
            )
        row = CollectionORM(
            collection_id=resolved_id,
            name=name,
            description=description,
            created_at=utc_now(),
        )
        self.session.add(row)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise CollectionAlreadyExistsError(
                f"Collection '{resolved_id}' already exists.",
                details={"collection_id": resolved_id},
            ) from exc
        await self.session.refresh(row)
        return Collection(
            collection_id=row.collection_id,
            name=row.name,
            description=row.description,
            document_count=0,
            created_at=_ensure_utc(row.created_at),
        )


class DocumentRepository:
    """Data access layer for documents and ingestion metadata."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_active_by_sha256(self, collection_id: str, sha256: str) -> DocumentORM | None:
        stmt = (
            select(DocumentORM)
            .where(
                DocumentORM.collection_id == collection_id,
                DocumentORM.sha256 == sha256,
                DocumentORM.status != DocumentStatus.failed.value,
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        filename: str,
        content_type: str,
        file_size_bytes: int,
        sha256: str,
        s3_key: str,
        status: DocumentStatus = DocumentStatus.queued,
    ) -> DocumentORM:
        now = utc_now()
        row = DocumentORM(
            id=document_id,
            collection_id=collection_id,
            filename=filename,
            content_type=content_type,
            file_size_bytes=file_size_bytes,
            sha256=sha256,
            s3_key=s3_key,
            status=status.value,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def get_by_id(self, document_id: UUID) -> DocumentORM | None:
        return await self.session.get(DocumentORM, document_id)

    async def list_documents(
        self,
        *,
        collection_id: str | None = None,
        status: DocumentStatus | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> tuple[list[DocumentListItem], str | None, bool]:
        stmt = select(DocumentORM)
        if collection_id is not None:
            stmt = stmt.where(DocumentORM.collection_id == collection_id)
        if status is not None:
            stmt = stmt.where(DocumentORM.status == status.value)

        if cursor is not None:
            cursor_ts, cursor_id = decode_cursor(cursor)
            stmt = stmt.where(
                or_(
                    DocumentORM.created_at < cursor_ts,
                    and_(
                        DocumentORM.created_at == cursor_ts,
                        DocumentORM.id < cursor_id,
                    ),
                )
            )

        stmt = stmt.order_by(desc(DocumentORM.created_at), desc(DocumentORM.id)).limit(limit + 1)
        rows = list((await self.session.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        next_cursor = (
            encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
            if has_more and page_rows
            else None
        )
        return [document_to_list_item(r) for r in page_rows], next_cursor, has_more

    async def update_status(
        self,
        document_id: UUID,
        *,
        status: DocumentStatus,
        progress: float | None = None,
        page_count: int | None = None,
        chunk_count: int | None = None,
    ) -> DocumentORM | None:
        doc = await self.session.get(DocumentORM, document_id)
        if doc is None:
            return None
        now = utc_now()
        doc.status = status.value
        doc.progress = progress
        if page_count is not None:
            doc.page_count = page_count
        if chunk_count is not None:
            doc.chunk_count = chunk_count
        doc.updated_at = now
        if status == DocumentStatus.ready:
            doc.completed_at = now
            doc.error_json = None
        await self.session.commit()
        await self.session.refresh(doc)
        return doc

    async def mark_failed(
        self,
        document_id: UUID,
        *,
        error: Error,
    ) -> DocumentORM | None:
        doc = await self.session.get(DocumentORM, document_id)
        if doc is None:
            return None
        now = utc_now()
        doc.status = DocumentStatus.failed.value
        doc.progress = None
        doc.error_json = error.model_dump(mode="json")
        doc.updated_at = now
        doc.completed_at = now
        await self.session.commit()
        await self.session.refresh(doc)
        return doc

    async def delete(self, document: DocumentORM) -> None:
        await self.session.delete(document)
        await self.session.commit()
