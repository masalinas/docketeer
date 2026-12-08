"""Pool 1 job processor consuming stream:parse, running DoclingParser, and handing off to stream:embed."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import constants
from app.core.exceptions import (
    EncryptedDocumentError,
    InvalidFileTypeError,
    ParserFailedError,
    ParserTransientError,
)
from app.core.logging import logger
from app.db.repositories import DocumentRepository
from app.models.common import DocumentStatus, Error, ErrorCode
from app.ports.blob_store import BlobStore
from app.ports.event_bus import EventBus
from app.ports.parser import DocumentParser
from app.ports.queue import QueueBackend
from app.workers.base import DocumentLockLease, StreamMessage

ALREADY_PARSED_STATUSES: frozenset[DocumentStatus] = frozenset(
    {
        DocumentStatus.embedding,
        DocumentStatus.indexing,
        DocumentStatus.ready,
    }
)


class ParseJobProcessor:
    """Executes parse/OCR/chunking lifecycle for stream:parse messages."""

    def __init__(
        self,
        *,
        redis: Redis,
        session_factory: async_sessionmaker[AsyncSession],
        blob_store: BlobStore,
        queue: QueueBackend,
        event_bus: EventBus,
        parser: DocumentParser,
        max_attempts: int = 3,
        lock_ttl_seconds: int = 30,
    ) -> None:
        self.redis = redis
        self.session_factory = session_factory
        self.blob_store = blob_store
        self.queue = queue
        self.event_bus = event_bus
        self.parser = parser
        self.max_attempts = max_attempts
        self.lock_ttl_seconds = lock_ttl_seconds

    async def process(self, message: StreamMessage) -> None:
        raw_doc_id = message.fields.get("document_id")
        if not raw_doc_id:
            logger.warning(
                "parse_msg_missing_document_id",
                consumer=message.consumer_name,
                msg_id=message.msg_id,
            )
            await self._ack(message.msg_id)
            return

        try:
            doc_id = UUID(raw_doc_id)
        except ValueError:
            logger.warning(
                "parse_msg_invalid_document_id",
                consumer=message.consumer_name,
                msg_id=message.msg_id,
                document_id=raw_doc_id,
            )
            await self._send_to_dlq(
                doc_id=raw_doc_id,
                collection_id=message.fields.get("collection_id", ""),
                msg_id=message.msg_id,
                code=ErrorCode.VALIDATION_ERROR,
                error_message=f"Invalid document_id UUID '{raw_doc_id}'",
                attempts=message.delivery_count,
            )
            await self._ack(message.msg_id)
            return

        async with self.session_factory() as session:
            doc = await DocumentRepository(session).get_by_id(doc_id)

        if doc is None:
            logger.info(
                "parse_msg_document_deleted",
                consumer=message.consumer_name,
                document_id=str(doc_id),
                msg_id=message.msg_id,
            )
            await self._ack(message.msg_id)
            return

        current_status = DocumentStatus(doc.status)
        if current_status in ALREADY_PARSED_STATUSES:
            logger.info(
                "parse_msg_already_parsed_idempotent_ack",
                consumer=message.consumer_name,
                document_id=str(doc_id),
                status=current_status.value,
            )
            await self._ack(message.msg_id)
            return

        # Pre-execution poison-pill guard
        if message.delivery_count > self.max_attempts:
            await self._handle_permanent_failure(
                doc_id=doc_id,
                collection_id=doc.collection_id,
                previous_status=current_status,
                msg_id=message.msg_id,
                code=ErrorCode.PARSER_FAILED,
                error_message=(
                    f"Parse job crashed or exceeded {self.max_attempts} attempts "
                    f"(delivery_count={message.delivery_count})."
                ),
                attempts=message.delivery_count,
            )
            return

        lock_key = f"{constants.LOCK_PREFIX_PARSE}:{doc_id}"
        async with DocumentLockLease(
            redis=self.redis,
            lock_key=lock_key,
            consumer_name=message.consumer_name,
            stream_name=constants.STREAM_PARSE,
            group_name=constants.GROUP_PARSE_WORKERS,
            msg_id=message.msg_id,
            ttl_seconds=self.lock_ttl_seconds,
        ) as lease:
            if not lease.acquired:
                logger.warning(
                    "parse_msg_lock_held_by_peer",
                    consumer=message.consumer_name,
                    document_id=str(doc_id),
                )
                return

            await self._execute_locked(
                doc_id=doc_id,
                collection_id=doc.collection_id,
                filename=doc.filename,
                content_type=doc.content_type,
                s3_key=doc.s3_key,
                previous_status=current_status,
                message=message,
            )

    async def _execute_locked(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        filename: str,
        content_type: str,
        s3_key: str,
        previous_status: DocumentStatus,
        message: StreamMessage,
    ) -> None:
        active_status = previous_status
        try:
            # Stage 1: Transition -> parsing
            await self._transition_status(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                new_status=DocumentStatus.parsing,
                progress=0.0,
            )
            active_status = DocumentStatus.parsing

            # Load raw bytes from S3
            raw_bytes = await self.blob_store.get_object(s3_key)
            if raw_bytes is None:
                await self._handle_permanent_failure(
                    doc_id=doc_id,
                    collection_id=collection_id,
                    previous_status=active_status,
                    msg_id=message.msg_id,
                    code=ErrorCode.DOCUMENT_NOT_FOUND,
                    error_message=f"Raw object '{s3_key}' not found in S3 storage.",
                    attempts=message.delivery_count,
                )
                return

            async def _emit_progress(done: int, total: int) -> None:
                if total <= 0:
                    return
                await self._best_effort_progress(
                    doc_id=doc_id,
                    collection_id=collection_id,
                    stage=DocumentStatus.parsing,
                    processed_units=done,
                    total_units=total,
                )

            result = await self.parser.parse_and_chunk(
                raw_bytes,
                filename=filename,
                content_type=content_type,
                document_id=doc_id,
                collection_id=collection_id,
                on_progress=_emit_progress,
            )

            # Stage 2: Transition -> chunking & persist S3 parsed artifacts
            await self._transition_status(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                new_status=DocumentStatus.chunking,
                progress=80.0,
                page_count=result.page_count,
            )
            active_status = DocumentStatus.chunking

            doc_id_str = str(doc_id)
            md_key = constants.parsed_md_key(doc_id_str)
            json_key = constants.parsed_json_key(doc_id_str)
            chunks_key = constants.parsed_chunks_key(doc_id_str)

            chunks_jsonl = "\n".join(c.model_dump_json() for c in result.chunks) + "\n"
            await self.blob_store.put_object(
                md_key, result.markdown.encode("utf-8"), "text/markdown"
            )
            await self.blob_store.put_object(
                json_key,
                json.dumps(result.document_json, ensure_ascii=False).encode("utf-8"),
                "application/json",
            )
            await self.blob_store.put_object(
                chunks_key, chunks_jsonl.encode("utf-8"), "application/x-ndjson"
            )

            # Stage 3: Hand off to stream:embed, update DB -> embedding, publish SSE, then XACK
            await self.queue.enqueue_embed_job(
                document_id=doc_id,
                collection_id=collection_id,
                chunks_s3_key=chunks_key,
                chunk_count=len(result.chunks),
                filename=filename,
            )

            await self._transition_status(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                new_status=DocumentStatus.embedding,
                progress=0.0,
                page_count=result.page_count,
                chunk_count=len(result.chunks),
            )

            await self._ack(message.msg_id)
            logger.info(
                "parse_job_completed",
                consumer=message.consumer_name,
                document_id=doc_id_str,
                attempt=message.delivery_count,
                engine=result.parser_engine,
                page_count=result.page_count,
                chunk_count=len(result.chunks),
                ocr_pages=result.ocr_pages,
            )

        except EncryptedDocumentError as exc:
            await self._handle_permanent_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                code=ErrorCode.ENCRYPTED_DOCUMENT,
                error_message=exc.message,
                attempts=message.delivery_count,
            )
        except InvalidFileTypeError as exc:
            await self._handle_permanent_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                code=ErrorCode.INVALID_FILE_TYPE,
                error_message=exc.message,
                attempts=message.delivery_count,
            )
        except ParserFailedError as exc:
            await self._handle_permanent_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                code=ErrorCode.PARSER_FAILED,
                error_message=exc.message,
                attempts=message.delivery_count,
            )
        except (ParserTransientError, ConnectionError, TimeoutError, RedisError, OSError) as exc:
            await self._handle_transient_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                error_message=str(exc),
                attempts=message.delivery_count,
                consumer=message.consumer_name,
            )
        except Exception as exc:
            logger.exception(
                "parse_job_unexpected_error",
                consumer=message.consumer_name,
                document_id=str(doc_id),
                attempt=message.delivery_count,
            )
            await self._handle_transient_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                error_message=f"Unexpected parse failure: {exc}",
                attempts=message.delivery_count,
                consumer=message.consumer_name,
            )

    async def _transition_status(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus,
        new_status: DocumentStatus,
        progress: float | None = None,
        page_count: int | None = None,
        chunk_count: int | None = None,
    ) -> None:
        async with self.session_factory() as session:
            await DocumentRepository(session).update_status(
                doc_id,
                status=new_status,
                progress=progress,
                page_count=page_count,
                chunk_count=chunk_count,
            )
        try:
            await self.event_bus.publish_status_changed(
                document_id=doc_id,
                collection_id=collection_id,
                previous_status=previous_status,
                status=new_status,
            )
        except Exception as exc:
            logger.warning("parse_event_publish_failed", document_id=str(doc_id), error=str(exc))

    async def _best_effort_progress(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        stage: DocumentStatus,
        processed_units: int,
        total_units: int,
    ) -> None:
        try:
            await self.event_bus.publish_progress(
                document_id=doc_id,
                collection_id=collection_id,
                stage=stage,
                processed_units=processed_units,
                total_units=total_units,
            )
        except Exception as exc:
            logger.warning("parse_progress_publish_failed", document_id=str(doc_id), error=str(exc))

    async def _handle_transient_failure(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus,
        msg_id: str,
        error_message: str,
        attempts: int,
        consumer: str,
    ) -> None:
        if attempts >= self.max_attempts:
            await self._handle_permanent_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=previous_status,
                msg_id=msg_id,
                code=ErrorCode.PARSER_FAILED,
                error_message=f"Exceeded maximum retry attempts ({self.max_attempts}): {error_message}",
                attempts=attempts,
            )
            return
        logger.warning(
            "parse_job_transient_error_leaving_unacked",
            consumer=consumer,
            document_id=str(doc_id),
            attempt=attempts,
            max_attempts=self.max_attempts,
            error=error_message,
        )

    async def _handle_permanent_failure(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus,
        msg_id: str,
        code: ErrorCode,
        error_message: str,
        attempts: int,
    ) -> None:
        err = Error(code=code, message=error_message)
        async with self.session_factory() as session:
            await DocumentRepository(session).mark_failed(doc_id, error=err)

        try:
            await self.event_bus.publish_status_changed(
                document_id=doc_id,
                collection_id=collection_id,
                previous_status=previous_status,
                status=DocumentStatus.failed,
                error=err,
            )
        except Exception as exc:
            logger.warning(
                "parse_failed_event_publish_error", document_id=str(doc_id), error=str(exc)
            )

        await self._send_to_dlq(
            doc_id=str(doc_id),
            collection_id=collection_id,
            msg_id=msg_id,
            code=code,
            error_message=error_message,
            attempts=attempts,
        )
        await self._ack(msg_id)
        logger.error(
            "parse_job_failed_routed_to_dlq",
            document_id=str(doc_id),
            code=code.value,
            attempts=attempts,
            error=error_message,
        )

    async def _send_to_dlq(
        self,
        *,
        doc_id: str,
        collection_id: str,
        msg_id: str,
        code: ErrorCode,
        error_message: str,
        attempts: int,
    ) -> None:
        await self.redis.xadd(
            constants.STREAM_PARSE_DEAD,
            {
                "document_id": doc_id,
                "collection_id": collection_id,
                "original_msg_id": msg_id,
                "error_code": code.value,
                "error_message": error_message,
                "attempts": str(attempts),
                "failed_at": datetime.now(UTC).isoformat(),
            },
        )

    async def _ack(self, msg_id: str) -> None:
        await self.redis.xack(constants.STREAM_PARSE, constants.GROUP_PARSE_WORKERS, msg_id)
