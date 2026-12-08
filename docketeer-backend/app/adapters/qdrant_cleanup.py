"""Qdrant VectorCleanupPort adapter with graceful behavior when unconfigured."""

from __future__ import annotations

from uuid import UUID

from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models as qmodels


class QdrantVectorCleaner:
    """Deletes vector points for a deleted document when Qdrant is configured."""

    def __init__(
        self,
        *,
        qdrant_url: str | None,
        collection_name: str = "chunks_active",
        api_key: str | None = None,
    ) -> None:
        self._qdrant_url = qdrant_url or None
        self._collection_name = collection_name
        self._api_key = api_key or None
        self._client: AsyncQdrantClient | None = (
            AsyncQdrantClient(url=self._qdrant_url, api_key=self._api_key, timeout=5)
            if self._qdrant_url
            else None
        )

    @property
    def is_enabled(self) -> bool:
        return self._client is not None

    async def delete_document_vectors(self, document_id: UUID) -> None:
        if self._client is None:
            return
        exists = await self._client.collection_exists(self._collection_name)
        if not exists:
            return
        await self._client.delete(
            collection_name=self._collection_name,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(
                    must=[
                        qmodels.FieldCondition(
                            key="document_id",
                            match=qmodels.MatchValue(value=str(document_id)),
                        )
                    ]
                )
            ),
            wait=True,
        )

    async def health_check(self) -> None:
        if self._client is None:
            return
        await self._client.get_collections()

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
