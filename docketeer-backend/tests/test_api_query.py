"""API tests for live POST /api/v1/query (JSON sync, SSE streaming, citations, and error mapping)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.core.exceptions import ModelUnavailableError, VectorStoreUnavailableError
from app.ports.embeddings import SparseVector
from app.ports.llm import ChatMessage, LLMResult, LLMStreamChunk
from app.ports.vector_store import ChunkPoint, RetrievedChunk
from tests.conftest import TestAppBundle


@dataclass
class _StubEmbedder:
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]

    async def health_check(self) -> None:
        return None

    @property
    def model_name(self) -> str:
        return "nomic-embed-text"

    @property
    def dimension(self) -> int:
        return 4


@dataclass
class _StubVectorStore:
    chunks: list[RetrievedChunk] = field(default_factory=list)
    fail: bool = False

    @property
    def active_collection_name(self) -> str:
        return "chunks_active"

    @property
    def physical_collection_name(self) -> str:
        return "chunks_nomic_embed_text_4"

    async def ensure_collection(self, dimension: int) -> None:
        return None

    async def upsert_document_chunks(
        self, *, document_id: UUID, points: list[ChunkPoint], ingestion_version: str
    ) -> int:
        return len(points)

    async def delete_document_vectors(self, document_id: UUID) -> None:
        return None

    async def hybrid_search(
        self,
        *,
        dense_vector: list[float],
        sparse_vector: SparseVector,
        collection_id: str,
        document_ids: list[UUID] | None = None,
        limit: int = 24,
    ) -> list[RetrievedChunk]:
        if self.fail:
            raise VectorStoreUnavailableError("Qdrant connection refused")
        return [
            c
            for c in self.chunks
            if c.collection_id == collection_id
            and (not document_ids or c.document_id in document_ids)
        ][:limit]

    async def health_check(self) -> None:
        return None


@dataclass
class _StubLLM:
    answer: str = "Breach notifications must be sent within 48 hours [1]."
    tokens: list[str] = field(
        default_factory=lambda: ["Breach notifications ", "within 48 hours [1]."]
    )
    fail_mid_stream: bool = False

    @property
    def model_name(self) -> str:
        return "qwen2.5:3b"

    async def generate(
        self, messages: list[ChatMessage], *, temperature: float = 0.1, max_tokens: int = 1024
    ) -> LLMResult:
        return LLMResult(
            text=self.answer,
            model=self.model_name,
            finish_reason="stop",
            prompt_tokens=64,
            completion_tokens=11,
            total_tokens=75,
        )

    async def stream(
        self, messages: list[ChatMessage], *, temperature: float = 0.1, max_tokens: int = 1024
    ) -> AsyncIterator[LLMStreamChunk]:
        for idx, tok in enumerate(self.tokens):
            if self.fail_mid_stream and idx == 1:
                raise ModelUnavailableError("Ollama generation timed out")
            yield LLMStreamChunk(delta=tok)
        yield LLMStreamChunk(
            finish_reason="stop", prompt_tokens=64, completion_tokens=11, total_tokens=75
        )

    async def health_check(self) -> None:
        return None


def _parse_sse_frames(raw_body: str) -> list[tuple[str, dict[str, object]]]:
    frames: list[tuple[str, dict[str, object]]] = []
    event_name = ""
    data_lines: list[str] = []
    for line in raw_body.replace("\r\n", "\n").split("\n"):
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif line == "" and (event_name or data_lines):
            frames.append((event_name, json.loads("\n".join(data_lines))))
            event_name = ""
            data_lines = []
    if event_name or data_lines:
        frames.append((event_name, json.loads("\n".join(data_lines))))
    return frames


def _wire_rag_doubles(
    app_bundle: TestAppBundle,
    *,
    chunks: list[RetrievedChunk],
    fail_qdrant: bool = False,
    fail_mid_stream: bool = False,
) -> None:
    svc = app_bundle.app.state.rag_query_service
    svc.embedding_provider = _StubEmbedder()
    svc.sparse_encoder = FastEmbedSparseEncoder(mode="hash_bm25")
    svc.vector_store = _StubVectorStore(chunks=chunks, fail=fail_qdrant)
    svc.llm_provider = _StubLLM(fail_mid_stream=fail_mid_stream)


async def test_api_query_sync_json_and_collection_not_found(app_bundle: TestAppBundle) -> None:
    doc_id = uuid4()
    _wire_rag_doubles(
        app_bundle,
        chunks=[
            RetrievedChunk(
                document_id=doc_id,
                collection_id="default",
                chunk_index=0,
                filename="dpa.pdf",
                page_number=2,
                section="Breach Notification",
                text="Security incidents are reported within 48 hours.",
                contextualized_text="Breach Notification\nSecurity incidents are reported within 48 hours.",
                score=0.91,
            )
        ],
    )

    resp = await app_bundle.client.post(
        "/api/v1/query",
        json={"query": "When are breaches reported?", "collection_id": "default", "stream": False},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"] == "Breach notifications must be sent within 48 hours [1]."
    assert body["model"] == "qwen2.5:3b"
    assert body["usage"]["total_tokens"] == 75
    assert body["usage"]["latency_ms"] >= 0
    assert len(body["sources"]) == 1
    assert body["sources"][0]["document_id"] == str(doc_id)
    assert body["sources"][0]["filename"] == "dpa.pdf"

    # Unknown collection -> 404 COLLECTION_NOT_FOUND
    missing = await app_bundle.client.post(
        "/api/v1/query",
        json={"query": "Anything?", "collection_id": "missing-col", "stream": False},
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "COLLECTION_NOT_FOUND"


async def test_api_query_sse_streaming_and_mid_stream_error(app_bundle: TestAppBundle) -> None:
    doc_id = uuid4()
    chunk = RetrievedChunk(
        document_id=doc_id,
        collection_id="default",
        chunk_index=1,
        filename="dpa.pdf",
        page_number=2,
        section="Breach Notification",
        text="Security incidents are reported within 48 hours.",
        contextualized_text="Breach Notification\nSecurity incidents are reported within 48 hours.",
        score=0.89,
    )
    _wire_rag_doubles(app_bundle, chunks=[chunk])

    resp = await app_bundle.client.post(
        "/api/v1/query",
        json={"query": "When are breaches reported?", "collection_id": "default", "stream": True},
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    assert resp.headers.get("x-accel-buffering") == "no"

    frames = _parse_sse_frames(resp.text)
    assert [ev for ev, _ in frames] == ["sources", "token", "token", "done"]
    assert frames[0][1]["sources"]  # non-empty citations
    assert frames[1][1]["index"] == 0
    assert frames[2][1]["index"] == 1
    assert frames[3][1]["finish_reason"] == "stop"

    # Mid-stream failure -> terminal error SSE event
    _wire_rag_doubles(app_bundle, chunks=[chunk], fail_mid_stream=True)
    err_resp = await app_bundle.client.post(
        "/api/v1/query",
        json={"query": "When are breaches reported?", "collection_id": "default", "stream": True},
    )
    assert err_resp.status_code == 200
    err_frames = _parse_sse_frames(err_resp.text)
    assert [ev for ev, _ in err_frames] == ["sources", "token", "error"]
    assert err_frames[-1][1]["error"]["code"] == "MODEL_UNAVAILABLE"  # type: ignore[index]


async def test_api_query_pre_stream_vector_store_unavailable_returns_503(
    app_bundle: TestAppBundle,
) -> None:
    _wire_rag_doubles(app_bundle, chunks=[], fail_qdrant=True)
    resp = await app_bundle.client.post(
        "/api/v1/query",
        json={"query": "Test outage", "collection_id": "default", "stream": True},
    )
    assert resp.status_code == 503
    assert resp.json()["code"] == "VECTOR_STORE_UNAVAILABLE"
