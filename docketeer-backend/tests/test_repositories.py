"""Unit tests for SQLAlchemy async repositories, deduplication, and cursor pagination."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import CollectionAlreadyExistsError, InvalidCursorError
from app.db.models import Base
from app.db.repositories import (
    CollectionRepository,
    DocumentRepository,
    decode_cursor,
    encode_cursor,
)
from app.db.session import create_engine_and_sessionmaker
from app.models.common import DocumentStatus


async def _make_session_factory():
    engine, factory = create_engine_and_sessionmaker("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, factory


async def test_default_collection_seeding_and_duplicate_rejection() -> None:
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            repo = CollectionRepository(session)
            await repo.ensure_default()
            await repo.ensure_default()  # idempotent

            cols = await repo.list_all()
            assert len(cols) == 1
            assert cols[0].collection_id == "default"
            assert cols[0].document_count == 0

            legal = await repo.create(name="Legal & Compliance", collection_id="legal")
            assert legal.collection_id == "legal"
            assert legal.document_count == 0

            with pytest.raises(CollectionAlreadyExistsError):
                await repo.create(name="Duplicate Default", collection_id="default")

            derived = await repo.create(name="HR Policies 2026")
            assert derived.collection_id == "hr-policies-2026"
    finally:
        await engine.dispose()


async def test_partial_unique_index_dedup_and_retry_after_failed() -> None:
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            col_repo = CollectionRepository(session)
            await col_repo.ensure_default()
            await col_repo.create(name="Legal", collection_id="legal")

            doc_repo = DocumentRepository(session)
            digest = "b" * 64
            first = await doc_repo.create(
                document_id=uuid4(),
                collection_id="default",
                filename="a.pdf",
                content_type="application/pdf",
                file_size_bytes=100,
                sha256=digest,
                s3_key="raw/default/1/a.pdf",
                status=DocumentStatus.queued,
            )
            first_id = first.id
            found = await doc_repo.find_active_by_sha256("default", digest)
            assert found is not None and found.id == first_id

            # Same digest in another collection is allowed
            other = await doc_repo.create(
                document_id=uuid4(),
                collection_id="legal",
                filename="a.pdf",
                content_type="application/pdf",
                file_size_bytes=100,
                sha256=digest,
                s3_key="raw/legal/2/a.pdf",
                status=DocumentStatus.queued,
            )
            assert other.collection_id == "legal"

            # Duplicate active in same collection raises IntegrityError
            with pytest.raises(IntegrityError):
                await doc_repo.create(
                    document_id=uuid4(),
                    collection_id="default",
                    filename="a-copy.pdf",
                    content_type="application/pdf",
                    file_size_bytes=100,
                    sha256=digest,
                    s3_key="raw/default/3/a-copy.pdf",
                    status=DocumentStatus.queued,
                )
            await session.rollback()

            # Once marked failed, re-uploading same sha256 in same collection succeeds
            first_row = await doc_repo.get_by_id(first_id)
            assert first_row is not None
            first_row.status = DocumentStatus.failed.value
            await session.commit()

            assert await doc_repo.find_active_by_sha256("default", digest) is None
            retry_doc = await doc_repo.create(
                document_id=uuid4(),
                collection_id="default",
                filename="a.pdf",
                content_type="application/pdf",
                file_size_bytes=100,
                sha256=digest,
                s3_key="raw/default/4/a.pdf",
                status=DocumentStatus.queued,
            )
            assert retry_doc.id != first_id
    finally:
        await engine.dispose()


async def test_cursor_pagination_and_filters() -> None:
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            col_repo = CollectionRepository(session)
            await col_repo.ensure_default()
            doc_repo = DocumentRepository(session)

            created_ids = []
            for idx in range(5):
                doc = await doc_repo.create(
                    document_id=uuid4(),
                    collection_id="default",
                    filename=f"doc-{idx}.pdf",
                    content_type="application/pdf",
                    file_size_bytes=100 + idx,
                    sha256=f"{idx:064x}",
                    s3_key=f"raw/default/{idx}/doc-{idx}.pdf",
                    status=DocumentStatus.ready if idx % 2 == 0 else DocumentStatus.queued,
                )
                created_ids.append(doc.id)
                await asyncio.sleep(0.005)

            seen_ids = []
            cursor: str | None = None
            while True:
                items, cursor, has_more = await doc_repo.list_documents(limit=2, cursor=cursor)
                seen_ids.extend([i.document_id for i in items])
                if not has_more:
                    assert cursor is None
                    break
                assert cursor is not None

            assert seen_ids == list(reversed(created_ids))

            ready_items, _, _ = await doc_repo.list_documents(status=DocumentStatus.ready)
            assert len(ready_items) == 3

            with pytest.raises(InvalidCursorError):
                decode_cursor("not-valid-base64!!!")

            encoded = encode_cursor(ready_items[0].created_at, ready_items[0].document_id)
            ts, uid = decode_cursor(encoded)
            assert uid == ready_items[0].document_id
            assert ts == ready_items[0].created_at
    finally:
        await engine.dispose()


async def test_document_status_updates_and_mark_failed() -> None:
    from app.models.common import Error, ErrorCode

    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            await CollectionRepository(session).ensure_default()
            doc_repo = DocumentRepository(session)
            doc_id = uuid4()
            await doc_repo.create(
                document_id=doc_id,
                collection_id="default",
                filename="report.pdf",
                content_type="application/pdf",
                file_size_bytes=512,
                sha256="c" * 64,
                s3_key=f"raw/default/{doc_id}/report.pdf",
            )
            updated = await doc_repo.update_status(
                doc_id,
                status=DocumentStatus.chunking,
                progress=80.0,
                page_count=12,
                chunk_count=34,
            )
            assert updated is not None
            assert updated.status == "chunking"
            assert updated.page_count == 12
            assert updated.chunk_count == 34

            failed = await doc_repo.mark_failed(
                doc_id,
                error=Error(code=ErrorCode.PARSER_FAILED, message="Corrupt PDF"),
            )
            assert failed is not None
            assert failed.status == "failed"
            assert failed.completed_at is not None
            assert failed.error_json == {
                "code": "PARSER_FAILED",
                "message": "Corrupt PDF",
                "details": None,
            }
    finally:
        await engine.dispose()
