"""Qdrant hybrid VectorStore adapter with model-versioned collections, alias, and atomic upserts."""

from __future__ import annotations

import re
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models as qmodels

from app.core.exceptions import VectorStoreUnavailableError
from app.core.logging import logger
from app.ports.embeddings import SparseVector
from app.ports.vector_store import ChunkPoint, RetrievedChunk

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_PAYLOAD_INDEX_FIELDS: tuple[str, ...] = ("collection_id", "document_id", "ingestion_version")


def slugify_model_name(model_name: str) -> str:
    """Convert an embedding model identifier into a Qdrant-safe lowercase snake_case slug."""
    slug = _SLUG_RE.sub("_", model_name.strip().lower()).strip("_")
    return slug or "model"


def build_physical_collection_name(model_name: str, dimension: int) -> str:
    """Build deterministic physical collection name `chunks_{model_slug}_{dim}`."""
    return f"chunks_{slugify_model_name(model_name)}_{dimension}"


def deterministic_point_id(document_id: UUID, chunk_index: int, ingestion_version: str) -> str:
    """Deterministic UUIDv5 point identifier scoped by document, chunk index, and ingestion run."""
    return str(uuid5(NAMESPACE_URL, f"{document_id}:{chunk_index}:{ingestion_version}"))


class QdrantVectorStore:
    """Hybrid dense+sparse Qdrant vector store with active alias and atomic versioned upserts."""

    def __init__(
        self,
        *,
        qdrant_url: str,
        model_name: str,
        dimension: int,
        alias_name: str = "chunks_active",
        api_key: str | None = None,
        prefer_grpc: bool = False,
        quantization_enabled: bool = True,
        upsert_batch_size: int = 128,
        auto_switch_alias: bool = False,
        timeout_seconds: int = 30,
        client: Any | None = None,
    ) -> None:
        self._qdrant_url = qdrant_url
        self._model_name = model_name
        self._dimension = dimension
        self._alias_name = alias_name
        self._physical_name = build_physical_collection_name(model_name, dimension)
        self._quantization_enabled = quantization_enabled
        self._upsert_batch_size = max(1, upsert_batch_size)
        self._auto_switch_alias = auto_switch_alias
        self._collection_ready = False
        self._owns_client = client is None
        self._client: Any = client or AsyncQdrantClient(
            url=qdrant_url,
            api_key=api_key or None,
            prefer_grpc=prefer_grpc,
            timeout=timeout_seconds,
            check_compatibility=False,  # Evita la petición inicial y elimina el warning
        )

    @property
    def active_collection_name(self) -> str:
        return self._alias_name

    @property
    def physical_collection_name(self) -> str:
        return self._physical_name

    async def ensure_collection(self, dimension: int) -> None:
        """Idempotently create physical collection, payload indexes, and active alias."""
        if dimension != self._dimension:
            self._dimension = dimension
            self._physical_name = build_physical_collection_name(self._model_name, dimension)
            self._collection_ready = False

        try:
            exists = await self._client.collection_exists(self._physical_name)
            if not exists:
                quantization_config: qmodels.QuantizationConfig | None = (
                    qmodels.ScalarQuantization(
                        scalar=qmodels.ScalarQuantizationConfig(
                            type=qmodels.ScalarType.INT8,
                            always_ram=True,
                        )
                    )
                    if self._quantization_enabled
                    else None
                )
                try:
                    await self._client.create_collection(
                        collection_name=self._physical_name,
                        vectors_config={
                            "dense": qmodels.VectorParams(
                                size=dimension,
                                distance=qmodels.Distance.COSINE,
                                on_disk=True,
                            )
                        },
                        sparse_vectors_config={
                            "sparse": qmodels.SparseVectorParams(
                                modifier=qmodels.Modifier.IDF,
                            )
                        },
                        quantization_config=quantization_config,
                    )
                    logger.info(
                        "qdrant_collection_created",
                        collection=self._physical_name,
                        dimension=dimension,
                        quantization_enabled=self._quantization_enabled,
                    )
                except Exception as exc:
                    if "already exists" not in str(exc).lower():
                        raise

            for field_name in _PAYLOAD_INDEX_FIELDS:
                await self._client.create_payload_index(
                    collection_name=self._physical_name,
                    field_name=field_name,
                    field_schema=qmodels.PayloadSchemaType.KEYWORD,
                )

            await self._ensure_alias()
            self._collection_ready = True
        except VectorStoreUnavailableError:
            raise
        except Exception as exc:
            raise VectorStoreUnavailableError(
                f"Failed to provision Qdrant collection '{self._physical_name}': {exc}"
            ) from exc

    async def _ensure_alias(self) -> None:
        aliases_resp = await self._client.get_aliases()
        existing_aliases = getattr(aliases_resp, "aliases", []) or []
        for alias_desc in existing_aliases:
            if alias_desc.alias_name == self._alias_name:
                if alias_desc.collection_name == self._physical_name:
                    return
                if not self._auto_switch_alias:
                    logger.warning(
                        "qdrant_alias_points_to_different_collection",
                        alias=self._alias_name,
                        current_collection=alias_desc.collection_name,
                        expected_collection=self._physical_name,
                    )
                    return
                await self._client.update_collection_aliases(
                    change_aliases_operations=[
                        qmodels.DeleteAliasOperation(
                            delete_alias=qmodels.DeleteAlias(alias_name=self._alias_name)
                        ),
                        qmodels.CreateAliasOperation(
                            create_alias=qmodels.CreateAlias(
                                collection_name=self._physical_name,
                                alias_name=self._alias_name,
                            )
                        ),
                    ]
                )
                logger.info(
                    "qdrant_alias_switched",
                    alias=self._alias_name,
                    previous_collection=alias_desc.collection_name,
                    collection=self._physical_name,
                )
                return

        await self._client.update_collection_aliases(
            change_aliases_operations=[
                qmodels.CreateAliasOperation(
                    create_alias=qmodels.CreateAlias(
                        collection_name=self._physical_name,
                        alias_name=self._alias_name,
                    )
                )
            ]
        )
        logger.info(
            "qdrant_alias_created",
            alias=self._alias_name,
            collection=self._physical_name,
        )

    async def upsert_document_chunks(
        self,
        *,
        document_id: UUID,
        points: list[ChunkPoint],
        ingestion_version: str,
    ) -> int:
        """Upsert versioned hybrid points in batches, then purge stale older-version points."""
        if not self._collection_ready:
            await self.ensure_collection(self._dimension)

        qdrant_points = [
            qmodels.PointStruct(
                id=deterministic_point_id(document_id, pt.chunk_index, ingestion_version),
                vector={
                    "dense": pt.dense_vector,
                    "sparse": qmodels.SparseVector(
                        indices=pt.sparse_vector.indices,
                        values=pt.sparse_vector.values,
                    ),
                },
                payload={
                    "document_id": str(pt.document_id),
                    "collection_id": pt.collection_id,
                    "chunk_index": pt.chunk_index,
                    "filename": pt.filename,
                    "page_number": pt.page_number,
                    "section": pt.section,
                    "text": pt.text,
                    "contextualized_text": pt.contextualized_text,
                    "token_count": pt.token_count,
                    "char_count": pt.char_count,
                    "ingestion_version": ingestion_version,
                },
            )
            for pt in points
        ]

        try:
            for offset in range(0, len(qdrant_points), self._upsert_batch_size):
                batch = qdrant_points[offset : offset + self._upsert_batch_size]
                await self._client.upsert(
                    collection_name=self._physical_name,
                    points=batch,
                    wait=True,
                )

            # Atomic stale-version cleanup: keep only points written in this ingestion_version
            await self._client.delete(
                collection_name=self._physical_name,
                points_selector=qmodels.FilterSelector(
                    filter=qmodels.Filter(
                        must=[
                            qmodels.FieldCondition(
                                key="document_id",
                                match=qmodels.MatchValue(value=str(document_id)),
                            )
                        ],
                        must_not=[
                            qmodels.FieldCondition(
                                key="ingestion_version",
                                match=qmodels.MatchValue(value=ingestion_version),
                            )
                        ],
                    )
                ),
                wait=True,
            )
            return len(points)
        except VectorStoreUnavailableError:
            raise
        except Exception as exc:
            raise VectorStoreUnavailableError(
                f"Failed to upsert chunks for document '{document_id}' into Qdrant: {exc}"
            ) from exc

    async def delete_document_vectors(self, document_id: UUID) -> None:
        """Delete all points for `document_id` from the active collection."""
        try:
            target = (
                self._alias_name
                if await self._client.collection_exists(self._alias_name)
                else self._physical_name
            )
            if not await self._client.collection_exists(target):
                return
            await self._client.delete(
                collection_name=target,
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
        except Exception as exc:
            raise VectorStoreUnavailableError(
                f"Failed to delete vectors for document '{document_id}': {exc}"
            ) from exc

    async def hybrid_search(
        self,
        *,
        dense_vector: list[float],
        sparse_vector: SparseVector,
        collection_id: str,
        document_ids: list[UUID] | None = None,
        limit: int = 24,
    ) -> list[RetrievedChunk]:
        """Execute hybrid dense + sparse BM25 RRF search scoped by collection_id and document_ids."""
        try:
            exists = await self._client.collection_exists(self._alias_name)
            if not exists:
                return []

            must_conditions: list[qmodels.Condition] = [
                qmodels.FieldCondition(
                    key="collection_id",
                    match=qmodels.MatchValue(value=collection_id),
                )
            ]
            if document_ids:
                must_conditions.append(
                    qmodels.FieldCondition(
                        key="document_id",
                        match=qmodels.MatchAny(any=[str(d) for d in document_ids]),
                    )
                )

            query_filter = qmodels.Filter(must=must_conditions)
            prefetch_limit = max(limit * 2, 20)
            prefetches: list[qmodels.Prefetch] = [
                qmodels.Prefetch(
                    query=dense_vector,
                    using="dense",
                    filter=query_filter,
                    limit=prefetch_limit,
                )
            ]
            if sparse_vector.indices:
                prefetches.append(
                    qmodels.Prefetch(
                        query=qmodels.SparseVector(
                            indices=sparse_vector.indices,
                            values=sparse_vector.values,
                        ),
                        using="sparse",
                        filter=query_filter,
                        limit=prefetch_limit,
                    )
                )

            response = await self._client.query_points(
                collection_name=self._alias_name,
                prefetch=prefetches,
                query=qmodels.FusionQuery(fusion=qmodels.Fusion.RRF),
                query_filter=query_filter,
                limit=limit,
                with_payload=True,
            )
            raw_points = getattr(response, "points", []) or []
            results: list[RetrievedChunk] = []
            for pt in raw_points:
                payload = getattr(pt, "payload", None) or {}
                raw_doc_id = payload.get("document_id")
                if not raw_doc_id:
                    continue
                results.append(
                    RetrievedChunk(
                        document_id=UUID(str(raw_doc_id)),
                        collection_id=str(payload.get("collection_id", collection_id)),
                        chunk_index=int(payload.get("chunk_index", 0)),
                        filename=str(payload.get("filename", "")),
                        page_number=(
                            int(payload["page_number"])
                            if payload.get("page_number") is not None
                            else None
                        ),
                        section=(
                            str(payload["section"]) if payload.get("section") is not None else None
                        ),
                        text=str(payload.get("text", "")),
                        contextualized_text=str(
                            payload.get("contextualized_text", payload.get("text", ""))
                        ),
                        score=float(getattr(pt, "score", 0.0) or 0.0),
                    )
                )
            return results
        except VectorStoreUnavailableError:
            raise
        except Exception as exc:
            raise VectorStoreUnavailableError(
                f"Hybrid search failed in Qdrant collection '{self._alias_name}': {exc}"
            ) from exc

    async def health_check(self) -> None:
        try:
            await self._client.get_collections()
        except Exception as exc:
            raise VectorStoreUnavailableError(f"Qdrant health check failed: {exc}") from exc

    async def close(self) -> None:
        if self._owns_client:
            await self._client.close()
