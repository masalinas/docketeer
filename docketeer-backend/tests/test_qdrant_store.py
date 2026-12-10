"""Unit tests for QdrantVectorStore hybrid collection provisioning and atomic versioned upserts."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qdrant_client.http import models as qmodels

from app.adapters.qdrant_store import (
    QdrantVectorStore,
    build_physical_collection_name,
    deterministic_point_id,
    slugify_model_name,
)
from app.core.exceptions import VectorStoreUnavailableError
from app.ports.embeddings import SparseVector
from app.ports.vector_store import ChunkPoint


class FakeAsyncQdrantClient:
    """In-memory mock matching the AsyncQdrantClient surface used by QdrantVectorStore."""

    def __init__(self) -> None:
        self.collections: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, str] = {}
        self.payload_indexes: dict[str, set[str]] = {}
        self.points: dict[str, dict[str, qmodels.PointStruct]] = {}
        self.upsert_batch_sizes: list[int] = []
        self.alias_operations: list[list[Any]] = []
        self.fail_on_upsert = False
        self.fail_on_query = False
        self.last_query_kwargs: dict[str, Any] | None = None

    def _resolve(self, name: str) -> str:
        return self.aliases.get(name, name)

    async def collection_exists(self, collection_name: str) -> bool:
        return self._resolve(collection_name) in self.collections

    async def create_collection(
        self,
        *,
        collection_name: str,
        vectors_config: Any,
        sparse_vectors_config: Any = None,
        quantization_config: Any = None,
    ) -> None:
        self.collections[collection_name] = {
            "vectors_config": vectors_config,
            "sparse_vectors_config": sparse_vectors_config,
            "quantization_config": quantization_config,
        }
        self.payload_indexes.setdefault(collection_name, set())
        self.points.setdefault(collection_name, {})

    async def create_payload_index(
        self, *, collection_name: str, field_name: str, field_schema: Any
    ) -> None:
        self.payload_indexes.setdefault(collection_name, set()).add(field_name)

    async def get_aliases(self) -> Any:
        return SimpleNamespace(
            aliases=[
                SimpleNamespace(alias_name=alias, collection_name=col)
                for alias, col in self.aliases.items()
            ]
        )

    async def update_collection_aliases(self, *, change_aliases_operations: list[Any]) -> None:
        self.alias_operations.append(list(change_aliases_operations))
        for op in change_aliases_operations:
            if isinstance(op, qmodels.DeleteAliasOperation):
                self.aliases.pop(op.delete_alias.alias_name, None)
            elif isinstance(op, qmodels.CreateAliasOperation):
                self.aliases[op.create_alias.alias_name] = op.create_alias.collection_name

    async def upsert(
        self, *, collection_name: str, points: list[qmodels.PointStruct], wait: bool = True
    ) -> None:
        if self.fail_on_upsert:
            raise RuntimeError("qdrant unavailable")
        target = self._resolve(collection_name)
        self.upsert_batch_sizes.append(len(points))
        store = self.points.setdefault(target, {})
        for pt in points:
            store[str(pt.id)] = pt

    async def delete(
        self, *, collection_name: str, points_selector: qmodels.FilterSelector, wait: bool = True
    ) -> None:
        target = self._resolve(collection_name)
        store = self.points.get(target, {})
        flt = points_selector.filter
        must = flt.must or []
        must_not = flt.must_not or []

        to_delete: list[str] = []
        for pid, pt in store.items():
            payload = pt.payload or {}
            if not self._matches_conditions(payload, must, require_all=True):
                continue
            if must_not and self._matches_conditions(payload, must_not, require_all=False):
                continue
            to_delete.append(pid)
        for pid in to_delete:
            store.pop(pid, None)

    @staticmethod
    def _matches_conditions(
        payload: dict[str, Any], conditions: list[Any], *, require_all: bool
    ) -> bool:
        results: list[bool] = []
        for cond in conditions:
            if isinstance(cond, qmodels.FieldCondition):
                if isinstance(cond.match, qmodels.MatchValue):
                    results.append(payload.get(cond.key) == cond.match.value)
                elif isinstance(cond.match, qmodels.MatchAny):
                    results.append(payload.get(cond.key) in cond.match.any)
        return all(results) if require_all else any(results)

    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b, strict=False))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return dot / (na * nb) if na > 0 and nb > 0 else 0.0

    @staticmethod
    def _sparse_dot(a: qmodels.SparseVector, b: qmodels.SparseVector) -> float:
        b_map = dict(zip(b.indices, b.values, strict=False))
        return sum(val * b_map.get(idx, 0.0) for idx, val in zip(a.indices, a.values, strict=False))

    async def query_points(
        self,
        *,
        collection_name: str,
        prefetch: list[qmodels.Prefetch] | None = None,
        query: Any = None,
        query_filter: qmodels.Filter | None = None,
        limit: int = 10,
        with_payload: bool = True,
    ) -> Any:
        if self.fail_on_query:
            raise RuntimeError("qdrant query failed")
        self.last_query_kwargs = {
            "collection_name": collection_name,
            "prefetch": prefetch,
            "query": query,
            "query_filter": query_filter,
            "limit": limit,
            "with_payload": with_payload,
        }
        target = self._resolve(collection_name)
        store = self.points.get(target, {})

        def _filter_points(flt: qmodels.Filter | None) -> list[qmodels.PointStruct]:
            if flt is None:
                return list(store.values())
            must = flt.must or []
            must_not = flt.must_not or []
            matched: list[qmodels.PointStruct] = []
            for pt in store.values():
                payload = pt.payload or {}
                if not self._matches_conditions(payload, must, require_all=True):
                    continue
                if must_not and self._matches_conditions(payload, must_not, require_all=False):
                    continue
                matched.append(pt)
            return matched

        rrf_scores: dict[str, float] = {}
        point_by_id: dict[str, qmodels.PointStruct] = {}
        for pf in prefetch or []:
            candidates = _filter_points(pf.filter or query_filter)
            scored_pf: list[tuple[float, qmodels.PointStruct]] = []
            for pt in candidates:
                vec_map = pt.vector if isinstance(pt.vector, dict) else {}
                if pf.using == "dense" and isinstance(pf.query, list):
                    dense_vec = vec_map.get("dense")
                    score = (
                        self._cosine(pf.query, dense_vec) if isinstance(dense_vec, list) else 0.0
                    )
                elif pf.using == "sparse" and isinstance(pf.query, qmodels.SparseVector):
                    sparse_vec = vec_map.get("sparse")
                    score = (
                        self._sparse_dot(pf.query, sparse_vec)
                        if isinstance(sparse_vec, qmodels.SparseVector)
                        else 0.0
                    )
                else:
                    score = 0.0
                scored_pf.append((score, pt))
            scored_pf.sort(key=lambda pair: pair[0], reverse=True)
            pf_limit = pf.limit or limit
            for rank, (_s, pt) in enumerate(scored_pf[:pf_limit], start=1):
                pid = str(pt.id)
                point_by_id[pid] = pt
                rrf_scores[pid] = rrf_scores.get(pid, 0.0) + 1.0 / (60.0 + rank)

        ranked_ids = sorted(rrf_scores, key=lambda pid: rrf_scores[pid], reverse=True)[:limit]
        return SimpleNamespace(
            points=[
                SimpleNamespace(
                    id=pid,
                    score=rrf_scores[pid],
                    payload=point_by_id[pid].payload if with_payload else None,
                )
                for pid in ranked_ids
            ]
        )

    async def get_collections(self) -> Any:
        return SimpleNamespace(collections=list(self.collections.keys()))

    async def close(self) -> None:
        pass


def _make_points(doc_id: UUID, count: int, dim: int = 4) -> list[ChunkPoint]:
    return [
        ChunkPoint(
            document_id=doc_id,
            collection_id="legal",
            chunk_index=i,
            filename="contract.pdf",
            page_number=i + 1,
            section=f"Section {i + 1}",
            text=f"Chunk body {i}",
            contextualized_text=f"Section {i + 1}\nChunk body {i}",
            token_count=12,
            char_count=30,
            dense_vector=[float(i + 1)] * dim,
            sparse_vector=SparseVector(indices=[10 + i, 20 + i], values=[1.0, 1.5]),
        )
        for i in range(count)
    ]


def test_model_slug_and_collection_naming() -> None:
    assert slugify_model_name("nomic-embed-text") == "nomic_embed_text"
    assert slugify_model_name("BAAI/bge-m3:latest") == "baai_bge_m3_latest"
    assert build_physical_collection_name("nomic-embed-text", 768) == "chunks_nomic_embed_text_768"
    doc_id = uuid4()
    p1 = deterministic_point_id(doc_id, 0, "v1")
    p2 = deterministic_point_id(doc_id, 0, "v1")
    p3 = deterministic_point_id(doc_id, 0, "v2")
    assert p1 == p2
    assert p1 != p3


@pytest.mark.asyncio
async def test_ensure_collection_creates_hybrid_schema_indexes_and_alias() -> None:
    fake_client = FakeAsyncQdrantClient()
    store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="nomic-embed-text",
        dimension=768,
        alias_name="chunks_active",
        quantization_enabled=True,
        client=fake_client,
    )

    await store.ensure_collection(768)
    # Idempotent second call
    await store.ensure_collection(768)

    physical = "chunks_nomic_embed_text_768"
    assert store.physical_collection_name == physical
    assert store.active_collection_name == "chunks_active"
    assert physical in fake_client.collections
    assert fake_client.aliases["chunks_active"] == physical

    cfg = fake_client.collections[physical]
    assert cfg["vectors_config"]["dense"].size == 768
    assert cfg["vectors_config"]["dense"].distance == qmodels.Distance.COSINE
    assert cfg["vectors_config"]["dense"].on_disk is True
    assert cfg["sparse_vectors_config"]["sparse"].modifier == qmodels.Modifier.IDF
    assert cfg["quantization_config"].scalar.type == qmodels.ScalarType.INT8
    assert fake_client.payload_indexes[physical] == {
        "collection_id",
        "document_id",
        "ingestion_version",
    }


@pytest.mark.asyncio
async def test_ensure_collection_preserves_or_switches_alias_based_on_flag() -> None:
    fake_client = FakeAsyncQdrantClient()
    old_store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="nomic-embed-text",
        dimension=768,
        alias_name="chunks_active",
        client=fake_client,
    )
    await old_store.ensure_collection(768)
    assert fake_client.aliases["chunks_active"] == "chunks_nomic_embed_text_768"

    # Default auto_switch_alias=False preserves existing alias safely
    new_store_safe = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="bge-m3",
        dimension=1024,
        alias_name="chunks_active",
        auto_switch_alias=False,
        client=fake_client,
    )
    await new_store_safe.ensure_collection(1024)
    assert "chunks_bge_m3_1024" in fake_client.collections
    assert fake_client.aliases["chunks_active"] == "chunks_nomic_embed_text_768"

    # Explicit auto_switch_alias=True atomically repoints alias without deleting old collection
    new_store_switch = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="bge-m3",
        dimension=1024,
        alias_name="chunks_active",
        auto_switch_alias=True,
        client=fake_client,
    )
    await new_store_switch.ensure_collection(1024)
    assert fake_client.aliases["chunks_active"] == "chunks_bge_m3_1024"
    assert "chunks_nomic_embed_text_768" in fake_client.collections
    last_ops = fake_client.alias_operations[-1]
    assert len(last_ops) == 2
    assert isinstance(last_ops[0], qmodels.DeleteAliasOperation)
    assert isinstance(last_ops[1], qmodels.CreateAliasOperation)


@pytest.mark.asyncio
async def test_atomic_versioned_upsert_replaces_stale_chunks_and_batches() -> None:
    fake_client = FakeAsyncQdrantClient()
    store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="nomic-embed-text",
        dimension=4,
        upsert_batch_size=4,
        client=fake_client,
    )
    doc_id = uuid4()
    other_doc_id = uuid4()

    # Initial indexing: 10 chunks for doc_id + 2 chunks for other_doc_id
    count1 = await store.upsert_document_chunks(
        document_id=doc_id,
        points=_make_points(doc_id, 10, dim=4),
        ingestion_version="ver-1",
    )
    await store.upsert_document_chunks(
        document_id=other_doc_id,
        points=_make_points(other_doc_id, 2, dim=4),
        ingestion_version="ver-other",
    )
    assert count1 == 10
    assert fake_client.upsert_batch_sizes[:3] == [4, 4, 2]

    # Re-index doc_id with fewer chunks (6 chunks) under ver-2
    count2 = await store.upsert_document_chunks(
        document_id=doc_id,
        points=_make_points(doc_id, 6, dim=4),
        ingestion_version="ver-2",
    )
    assert count2 == 6

    all_points = list(fake_client.points[store.physical_collection_name].values())
    doc_points = [p for p in all_points if p.payload and p.payload["document_id"] == str(doc_id)]
    other_points = [
        p for p in all_points if p.payload and p.payload["document_id"] == str(other_doc_id)
    ]

    assert len(doc_points) == 6
    assert all(p.payload and p.payload["ingestion_version"] == "ver-2" for p in doc_points)
    assert len(other_points) == 2

    # Clean delete removes only target document points
    await store.delete_document_vectors(doc_id)
    remaining = list(fake_client.points[store.physical_collection_name].values())
    assert len(remaining) == 2
    assert all(p.payload and p.payload["document_id"] == str(other_doc_id) for p in remaining)


@pytest.mark.asyncio
async def test_qdrant_upsert_error_raises_vector_store_unavailable() -> None:
    fake_client = FakeAsyncQdrantClient()
    store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="nomic-embed-text",
        dimension=4,
        client=fake_client,
    )
    await store.ensure_collection(4)
    fake_client.fail_on_upsert = True

    with pytest.raises(VectorStoreUnavailableError):
        await store.upsert_document_chunks(
            document_id=uuid4(),
            points=_make_points(uuid4(), 1, dim=4),
            ingestion_version="ver-err",
        )


@pytest.mark.asyncio
async def test_hybrid_search_enforces_collection_and_document_scoping_with_rrf() -> None:
    fake_client = FakeAsyncQdrantClient()
    store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="nomic-embed-text",
        dimension=4,
        client=fake_client,
    )

    # Empty store before provisioning returns [] cleanly
    empty = await store.hybrid_search(
        dense_vector=[1.0, 0.0, 0.0, 0.0],
        sparse_vector=SparseVector(indices=[10], values=[1.0]),
        collection_id="legal",
        limit=5,
    )
    assert empty == []

    legal_doc_a = uuid4()
    legal_doc_b = uuid4()
    finance_doc = uuid4()

    await store.upsert_document_chunks(
        document_id=legal_doc_a,
        points=[
            ChunkPoint(
                document_id=legal_doc_a,
                collection_id="legal",
                chunk_index=0,
                filename="msa.pdf",
                page_number=2,
                section="Termination",
                text="30 days written notice for termination.",
                contextualized_text="Termination: 30 days written notice.",
                token_count=8,
                char_count=39,
                dense_vector=[1.0, 0.0, 0.0, 0.0],
                sparse_vector=SparseVector(indices=[100, 200], values=[2.0, 1.0]),
            )
        ],
        ingestion_version="v1",
    )
    await store.upsert_document_chunks(
        document_id=legal_doc_b,
        points=[
            ChunkPoint(
                document_id=legal_doc_b,
                collection_id="legal",
                chunk_index=0,
                filename="nda.pdf",
                page_number=1,
                section="Confidentiality",
                text="Confidential information lasts 5 years.",
                contextualized_text="Confidentiality: lasts 5 years.",
                token_count=7,
                char_count=39,
                dense_vector=[0.0, 1.0, 0.0, 0.0],
                sparse_vector=SparseVector(indices=[300], values=[1.5]),
            )
        ],
        ingestion_version="v1",
    )
    await store.upsert_document_chunks(
        document_id=finance_doc,
        points=[
            ChunkPoint(
                document_id=finance_doc,
                collection_id="finance",
                chunk_index=0,
                filename="budget.pdf",
                page_number=1,
                section="Q4",
                text="30 days invoice payment terms.",
                contextualized_text="Q4: 30 days invoice payment terms.",
                token_count=7,
                char_count=30,
                dense_vector=[1.0, 0.0, 0.0, 0.0],
                sparse_vector=SparseVector(indices=[100], values=[2.0]),
            )
        ],
        ingestion_version="v1",
    )

    # Collection scoping excludes finance_doc even though its vector matches closely
    legal_hits = await store.hybrid_search(
        dense_vector=[1.0, 0.0, 0.0, 0.0],
        sparse_vector=SparseVector(indices=[100], values=[1.0]),
        collection_id="legal",
        limit=5,
    )
    assert [h.document_id for h in legal_hits] == [legal_doc_a, legal_doc_b]
    assert all(h.collection_id == "legal" for h in legal_hits)
    assert legal_hits[0].filename == "msa.pdf"
    assert legal_hits[0].page_number == 2
    assert legal_hits[0].score > 0

    # Verify RRF fusion query and dense+sparse prefetches were passed to Qdrant
    assert fake_client.last_query_kwargs is not None
    assert isinstance(fake_client.last_query_kwargs["query"], qmodels.FusionQuery)
    assert fake_client.last_query_kwargs["query"].fusion == qmodels.Fusion.RRF
    assert len(fake_client.last_query_kwargs["prefetch"]) == 2

    # Document subset scoping restricts to legal_doc_b only
    subset_hits = await store.hybrid_search(
        dense_vector=[1.0, 0.0, 0.0, 0.0],
        sparse_vector=SparseVector(indices=[100], values=[1.0]),
        collection_id="legal",
        document_ids=[legal_doc_b],
        limit=5,
    )
    assert [h.document_id for h in subset_hits] == [legal_doc_b]

    # Query outage wraps into VectorStoreUnavailableError
    fake_client.fail_on_query = True
    with pytest.raises(VectorStoreUnavailableError):
        await store.hybrid_search(
            dense_vector=[1.0, 0.0, 0.0, 0.0],
            sparse_vector=SparseVector(indices=[100], values=[1.0]),
            collection_id="legal",
            limit=5,
        )
