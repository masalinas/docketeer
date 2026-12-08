"""Valkey / Redis Streams QueueBackend adapter."""

from __future__ import annotations

from uuid import UUID

from redis.asyncio import Redis

from app.core import constants


class RedisStreamQueue:
    """Queue producer publishing parse jobs onto Redis Streams."""

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def enqueue_parse_job(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        s3_key: str,
        filename: str,
        content_type: str,
        sha256: str,
    ) -> str:
        payload: dict[str | bytes, str | bytes] = {
            "document_id": str(document_id),
            "collection_id": collection_id,
            "s3_key": s3_key,
            "filename": filename,
            "content_type": content_type,
            "sha256": sha256,
        }
        msg_id = await self.redis.xadd(constants.STREAM_PARSE, payload)  # type: ignore[arg-type]
        return msg_id.decode("utf-8") if isinstance(msg_id, bytes) else str(msg_id)

    async def enqueue_embed_job(
        self,
        *,
        document_id: UUID,
        collection_id: str,
        chunks_s3_key: str,
        chunk_count: int,
        filename: str,
    ) -> str:
        payload: dict[str | bytes, str | bytes] = {
            "document_id": str(document_id),
            "collection_id": collection_id,
            "chunks_s3_key": chunks_s3_key,
            "chunk_count": str(chunk_count),
            "filename": filename,
        }
        msg_id = await self.redis.xadd(constants.STREAM_EMBED, payload)  # type: ignore[arg-type]
        return msg_id.decode("utf-8") if isinstance(msg_id, bytes) else str(msg_id)

    async def health_check(self) -> None:
        pong = await self.redis.ping()
        if not pong:
            raise ConnectionError("Redis PING returned falsy response")
