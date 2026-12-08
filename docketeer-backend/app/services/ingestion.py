"""Ingestion orchestration service coordinating validation, S3, PostgreSQL, Redis Streams, and SSE."""

from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import constants
from app.core.config import Settings
from app.core.exceptions import (
    CollectionNotFoundError,
    DocumentNotFoundError,
    ServiceUnavailableError,
    VectorStoreUnavailableError,
)
from app.core.logging import logger
from app.db.repositories import CollectionRepository, DocumentRepository
from app.models.common import DocumentStatus
from app.models.documents import DocumentUploadItem
from app.ports.blob_store import BlobStore
from app.ports.event_bus import EventBus
from app.ports.queue import QueueBackend
from app.ports.vector_cleanup import VectorCleanupPort
from app.services.validation import validate_and_read_uploads


class IngestionService:
    """Orchestrates document upload, deduplication, enqueueing, and cross-store deletion."""

    def __init__(
        self,
        *,
        settings: Settings,
        blob_store: BlobStore,
        queue: QueueBackend,
        event_bus: EventBus,
        vector_cleanup: VectorCleanupPort,
    ) -> None:
        self.settings = settings
        self.blob_store = blob_store
        self.queue = queue
        self.event_bus = event_bus
        self.vector_cleanup = vector_cleanup

    async def ingest_uploads(
        self,
        session: AsyncSession,
        *,
        files: list[UploadFile],
        collection_id: str,
    ) -> list[DocumentUploadItem]:
        col_repo = CollectionRepository(session)
        if not await col_repo.exists(collection_id):
            raise CollectionNotFoundError(
                f"Collection '{collection_id}' does not exist.",
                details={"collection_id": collection_id},
            )

        validated = await validate_and_read_uploads(
            files,
            max_files=self.settings.max_files_per_request,
            max_file_size_bytes=self.settings.max_file_size_bytes,
            chunk_size_bytes=self.settings.upload_chunk_size_bytes,
        )

        doc_repo = DocumentRepository(session)
        results: list[DocumentUploadItem] = []

        for item in validated:
            existing = await doc_repo.find_active_by_sha256(collection_id, item.sha256)
            if existing is not None:
                results.append(
                    DocumentUploadItem(
                        document_id=existing.id,
                        filename=existing.filename,
                        collection_id=existing.collection_id,
                        status=DocumentStatus(existing.status),
                        deduplicated=True,
                    )
                )
                continue

            doc_id = uuid4()
            s3_key = constants.raw_s3_key(collection_id, str(doc_id), item.filename)

            try:
                await self.blob_store.put_object(s3_key, item.data, item.content_type)
            except Exception as exc:
                logger.error("s3_upload_failed", s3_key=s3_key, error=str(exc))
                raise ServiceUnavailableError(
                    "Object storage is temporarily unavailable while storing document.",
                    details={"dependency": "s3"},
                ) from exc

            try:
                doc_row = await doc_repo.create(
                    document_id=doc_id,
                    collection_id=collection_id,
                    filename=item.filename,
                    content_type=item.content_type,
                    file_size_bytes=item.file_size_bytes,
                    sha256=item.sha256,
                    s3_key=s3_key,
                    status=DocumentStatus.queued,
                )
            except IntegrityError:
                await session.rollback()
                # Concurrent duplicate won the partial unique index race; clean up our duplicate blob
                await self._best_effort_delete_object(s3_key)
                winner = await doc_repo.find_active_by_sha256(collection_id, item.sha256)
                if winner is not None:
                    results.append(
                        DocumentUploadItem(
                            document_id=winner.id,
                            filename=winner.filename,
                            collection_id=winner.collection_id,
                            status=DocumentStatus(winner.status),
                            deduplicated=True,
                        )
                    )
                    continue
                raise
            except Exception as exc:
                await session.rollback()
                await self._best_effort_delete_object(s3_key)
                logger.error("db_insert_failed", document_id=str(doc_id), error=str(exc))
                raise ServiceUnavailableError(
                    "Database error while persisting document metadata.",
                    details={"dependency": "postgres"},
                ) from exc

            try:
                await self.queue.enqueue_parse_job(
                    document_id=doc_row.id,
                    collection_id=collection_id,
                    s3_key=s3_key,
                    filename=item.filename,
                    content_type=item.content_type,
                    sha256=item.sha256,
                )
            except Exception as exc:
                # Compensate: remove DB row and S3 blob so no orphaned queued doc remains
                logger.error("queue_enqueue_failed", document_id=str(doc_id), error=str(exc))
                try:
                    await doc_repo.delete(doc_row)
                except Exception:
                    await session.rollback()
                await self._best_effort_delete_object(s3_key)
                raise ServiceUnavailableError(
                    "Message broker is temporarily unavailable while enqueueing parse job.",
                    details={"dependency": "redis"},
                ) from exc

            try:
                await self.event_bus.publish_status_changed(
                    document_id=doc_row.id,
                    collection_id=collection_id,
                    previous_status=None,
                    status=DocumentStatus.queued,
                )
            except Exception as exc:
                # Best-effort real-time notification; document is safely persisted & queued
                logger.warning("event_publish_failed", document_id=str(doc_id), error=str(exc))

            results.append(
                DocumentUploadItem(
                    document_id=doc_row.id,
                    filename=doc_row.filename,
                    collection_id=doc_row.collection_id,
                    status=DocumentStatus.queued,
                    deduplicated=False,
                )
            )

        return results

    async def delete_document(self, session: AsyncSession, *, document_id: UUID) -> None:
        doc_repo = DocumentRepository(session)
        doc = await doc_repo.get_by_id(document_id)
        if doc is None:
            raise DocumentNotFoundError(
                f"Document '{document_id}' was not found.",
                details={"document_id": str(document_id)},
            )

        raw_prefix = constants.raw_s3_prefix(doc.collection_id, str(doc.id))
        parsed_prefix = constants.parsed_s3_prefix(str(doc.id))

        try:
            await self.blob_store.delete_prefix(raw_prefix)
            await self.blob_store.delete_prefix(parsed_prefix)
        except Exception as exc:
            logger.error("s3_delete_failed", document_id=str(document_id), error=str(exc))
            raise ServiceUnavailableError(
                "Object storage failed while deleting document blobs.",
                details={"dependency": "s3", "document_id": str(document_id)},
            ) from exc

        try:
            await self.vector_cleanup.delete_document_vectors(doc.id)
        except Exception as exc:
            logger.error("vector_delete_failed", document_id=str(document_id), error=str(exc))
            raise VectorStoreUnavailableError(
                "Vector store failed while deleting document chunks.",
                details={"dependency": "qdrant", "document_id": str(document_id)},
            ) from exc

        await doc_repo.delete(doc)

    async def _best_effort_delete_object(self, key: str) -> None:
        try:
            await self.blob_store.delete_object(key)
        except Exception as exc:
            logger.warning("s3_cleanup_failed", s3_key=key, error=str(exc))
