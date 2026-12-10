"""Pool 2 job processor consuming stream:embed, generating hybrid vectors, and indexing into Qdrant."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import constants
from app.core.exceptions import (
    EmbeddingFailedError,
    EmbeddingTransientError,
    VectorStoreUnavailableError,
)
from app.core.logging import logger
from app.db.repositories import DocumentRepository
from app.models.common import DocumentStatus, Error, ErrorCode
from app.ports.blob_store import BlobStore
from app.ports.embeddings import EmbeddingProvider, SparseEncoder
from app.ports.event_bus import EventBus
from app.ports.parser import ParsedChunk
from app.ports.vector_store import ChunkPoint, VectorStore
from app.workers.base import DocumentLockLease, StreamMessage


class EmbedJobProcessor:
    """Executes dense+sparse embedding and atomic Qdrant indexing for stream:embed messages."""

    def __init__(
        self,
        *,
        redis: Redis,
        session_factory: async_sessionmaker[AsyncSession],
        blob_store: BlobStore,
        event_bus: EventBus,
        embedding_provider: EmbeddingProvider,
        sparse_encoder: SparseEncoder,
        vector_store: VectorStore,
        batch_size: int = 32,
        max_attempts: int = 3,
        lock_ttl_seconds: int = 30,
    ) -> None:
        self.redis = redis
        self.session_factory = session_factory
        self.blob_store = blob_store
        self.event_bus = event_bus
        self.embedding_provider = embedding_provider
        self.sparse_encoder = sparse_encoder
        self.vector_store = vector_store
        self.batch_size = max(1, batch_size)
        self.max_attempts = max_attempts
        self.lock_ttl_seconds = lock_ttl_seconds

    async def process(self, message: StreamMessage) -> None:
        raw_doc_id = message.fields.get("document_id")
        if not raw_doc_id:
            logger.warning(
                "embed_msg_missing_document_id",
                consumer=message.consumer_name,
                msg_id=message.msg_id,
            )
            await self._ack(message.msg_id)
            return

        try:
            doc_id = UUID(raw_doc_id)
        except ValueError:
            logger.warning(
                "embed_msg_invalid_document_id",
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
                "embed_msg_document_deleted",
                consumer=message.consumer_name,
                document_id=str(doc_id),
                msg_id=message.msg_id,
            )
            await self._ack(message.msg_id)
            return

        current_status = DocumentStatus(doc.status)
        if current_status == DocumentStatus.ready:
            logger.info(
                "embed_msg_already_ready_idempotent_ack",
                consumer=message.consumer_name,
                document_id=str(doc_id),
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
                code=ErrorCode.EMBEDDING_FAILED,
                error_message=(
                    f"Embed job crashed or exceeded {self.max_attempts} attempts "
                    f"(delivery_count={message.delivery_count})."
                ),
                attempts=message.delivery_count,
            )
            return

        lock_key = f"{constants.LOCK_PREFIX_EMBED}:{doc_id}"
        async with DocumentLockLease(
            redis=self.redis,
            lock_key=lock_key,
            consumer_name=message.consumer_name,
            stream_name=constants.STREAM_EMBED,
            group_name=constants.GROUP_EMBED_WORKERS,
            msg_id=message.msg_id,
            ttl_seconds=self.lock_ttl_seconds,
        ) as lease:
            if not lease.acquired:
                logger.warning(
                    "embed_msg_lock_held_by_peer",
                    consumer=message.consumer_name,
                    document_id=str(doc_id),
                )
                return

            await self._execute_locked(
                doc_id=doc_id,
                collection_id=doc.collection_id,
                previous_status=current_status,
                message=message,
            )

    async def _execute_locked(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus,
        message: StreamMessage,
    ) -> None:
        active_status = previous_status
        try:
            if active_status != DocumentStatus.embedding:
                await self._transition_status(
                    doc_id=doc_id,
                    collection_id=collection_id,
                    previous_status=active_status,
                    new_status=DocumentStatus.embedding,
                    progress=0.0,
                )
                active_status = DocumentStatus.embedding

            chunks_key = message.fields.get("chunks_s3_key") or constants.parsed_chunks_key(
                str(doc_id)
            )
            raw_jsonl = await self.blob_store.get_object(chunks_key)
            if raw_jsonl is None:
                await self._handle_permanent_failure(
                    doc_id=doc_id,
                    collection_id=collection_id,
                    previous_status=active_status,
                    msg_id=message.msg_id,
                    code=ErrorCode.DOCUMENT_NOT_FOUND,
                    error_message=f"Parsed chunks artifact '{chunks_key}' not found in S3 storage.",
                    attempts=message.delivery_count,
                )
                return

            chunks = self._parse_chunks_jsonl(raw_jsonl, chunks_key=chunks_key)
            total_chunks = len(chunks)

            # Stage 1: Batched dense + sparse embedding generation with SSE progress updates
            points: list[ChunkPoint] = []
            processed = 0
            for offset in range(0, total_chunks, self.batch_size):
                batch = chunks[offset : offset + self.batch_size]
                dense_texts = [c.contextualized_text for c in batch]
                sparse_texts = [f"{c.section}\n{c.text}" if c.section else c.text for c in batch]

                dense_vectors, sparse_vectors = await asyncio.gather(
                    self.embedding_provider.embed_documents(dense_texts),
                    self.sparse_encoder.encode_documents(sparse_texts),
                )
                if len(dense_vectors) != len(batch) or len(sparse_vectors) != len(batch):
                    raise EmbeddingFailedError(
                        "Embedding/sparse vector batch length mismatch against chunk batch."
                    )

                for chunk, dense_vec, sparse_vec in zip(
                    batch, dense_vectors, sparse_vectors, strict=True
                ):
                    points.append(
                        ChunkPoint(
                            document_id=chunk.document_id,
                            collection_id=chunk.collection_id,
                            chunk_index=chunk.chunk_index,
                            filename=chunk.filename,
                            page_number=chunk.page_number,
                            section=chunk.section,
                            text=chunk.text,
                            contextualized_text=chunk.contextualized_text,
                            token_count=chunk.token_count,
                            char_count=chunk.char_count,
                            dense_vector=dense_vec,
                            sparse_vector=sparse_vec,
                        )
                    )

                processed += len(batch)
                await self._best_effort_progress(
                    doc_id=doc_id,
                    collection_id=collection_id,
                    stage=DocumentStatus.embedding,
                    processed_units=processed,
                    total_units=total_chunks,
                )

            # Stage 2: Transition -> indexing & atomic versioned upsert in Qdrant
            await self._transition_status(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                new_status=DocumentStatus.indexing,
                progress=85.0,
                chunk_count=total_chunks,
            )
            active_status = DocumentStatus.indexing

            ingestion_version = str(uuid4())
            await self.vector_store.ensure_collection(self.embedding_provider.dimension)
            upserted = await self.vector_store.upsert_document_chunks(
                document_id=doc_id,
                points=points,
                ingestion_version=ingestion_version,
            )

            # Stage 3: Transition -> ready, publish SSE, then XACK
            await self._transition_status(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                new_status=DocumentStatus.ready,
                progress=100.0,
                chunk_count=total_chunks,
            )
            await self._ack(message.msg_id)
            logger.info(
                "embed_job_completed",
                consumer=message.consumer_name,
                document_id=str(doc_id),
                attempt=message.delivery_count,
                chunk_count=upserted,
                ingestion_version=ingestion_version,
                collection=self.vector_store.physical_collection_name,
            )

        except EmbeddingFailedError as exc:
            await self._handle_permanent_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                code=ErrorCode.EMBEDDING_FAILED,
                error_message=exc.message,
                attempts=message.delivery_count,
            )
        except VectorStoreUnavailableError as exc:
            await self._handle_transient_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                code=ErrorCode.VECTOR_STORE_UNAVAILABLE,
                error_message=exc.message,
                attempts=message.delivery_count,
                consumer=message.consumer_name,
            )
        except (EmbeddingTransientError, ConnectionError, TimeoutError, RedisError, OSError) as exc:
            await self._handle_transient_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                code=ErrorCode.EMBEDDING_FAILED,
                error_message=str(exc),
                attempts=message.delivery_count,
                consumer=message.consumer_name,
            )
        except Exception as exc:
            logger.exception(
                "embed_job_unexpected_error",
                consumer=message.consumer_name,
                document_id=str(doc_id),
                attempt=message.delivery_count,
            )
            await self._handle_transient_failure(
                doc_id=doc_id,
                collection_id=collection_id,
                previous_status=active_status,
                msg_id=message.msg_id,
                code=ErrorCode.EMBEDDING_FAILED,
                error_message=f"Unexpected embed failure: {exc}",
                attempts=message.delivery_count,
                consumer=message.consumer_name,
            )

    @staticmethod
    def _parse_chunks_jsonl(raw_jsonl: bytes, *, chunks_key: str) -> list[ParsedChunk]:
        try:
            decoded = raw_jsonl.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise EmbeddingFailedError(
                f"Chunks artifact '{chunks_key}' is not valid UTF-8: {exc}"
            ) from exc

        chunks: list[ParsedChunk] = []
        for line_no, raw_line in enumerate(decoded.splitlines(), start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                chunks.append(ParsedChunk.model_validate_json(line))
            except ValidationError as exc:
                raise EmbeddingFailedError(
                    f"Corrupt chunk JSON at '{chunks_key}' line {line_no}: {exc}"
                ) from exc

        if not chunks:
            raise EmbeddingFailedError(f"Chunks artifact '{chunks_key}' contains zero chunks.")
        return chunks

    async def _transition_status(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus,
        new_status: DocumentStatus,
        progress: float | None = None,
        chunk_count: int | None = None,
    ) -> None:
        async with self.session_factory() as session:
            await DocumentRepository(session).update_status(
                doc_id,
                status=new_status,
                progress=progress,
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
            logger.warning("embed_event_publish_failed", document_id=str(doc_id), error=str(exc))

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
            logger.warning("embed_progress_publish_failed", document_id=str(doc_id), error=str(exc))

    async def _handle_transient_failure(
        self,
        *,
        doc_id: UUID,
        collection_id: str,
        previous_status: DocumentStatus,
        msg_id: str,
        code: ErrorCode,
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
                code=code,
                error_message=(
                    f"Exceeded maximum retry attempts ({self.max_attempts}): {error_message}"
                ),
                attempts=attempts,
            )
            return
        logger.warning(
            "embed_job_transient_error_leaving_unacked",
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
                "embed_failed_event_publish_error", document_id=str(doc_id), error=str(exc)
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
            "embed_job_failed_routed_to_dlq",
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
            constants.STREAM_EMBED_DEAD,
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
        await self.redis.xack(constants.STREAM_EMBED, constants.GROUP_EMBED_WORKERS, msg_id)
