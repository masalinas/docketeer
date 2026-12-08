"""API tests for GET /api/v1/health and POST /api/v1/query contract stub."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.core.exceptions import EmbeddingTransientError, ModelUnavailableError
from app.ports.llm import ChatMessage, LLMResult, LLMStreamChunk
from app.ports.vector_store import RetrievedChunk
from tests.conftest import TestAppBundle


@dataclass
class _StubHealthLLM:
    fail: bool = False

    @property
    def model_name(self) -> str:
        return "qwen2.5:3b"

    async def generate(
        self, messages: list[ChatMessage], *, temperature: float = 0.1, max_tokens: int = 1024
    ) -> LLMResult:
        return LLMResult(text="ok", model=self.model_name)

    async def stream(
        self, messages: list[ChatMessage], *, temperature: float = 0.1, max_tokens: int = 1024
    ) -> AsyncIterator[LLMStreamChunk]:
        yield LLMStreamChunk(delta="ok", finish_reason="stop")

    async def health_check(self) -> None:
        if self.fail:
            raise ModelUnavailableError("Ollama LLM unreachable")


@dataclass
class _StubHealthReranker:
    fail: bool = False

    @property
    def is_enabled(self) -> bool:
        return True

    async def rerank(
        self, *, query: str, candidates: list[RetrievedChunk], top_k: int
    ) -> list[RetrievedChunk]:
        return candidates[:top_k]

    async def health_check(self) -> None:
        if self.fail:
            raise ModelUnavailableError("Reranker unreachable")


@dataclass
class _StubHealthEmbedder:
    fail: bool = False

    @property
    def model_name(self) -> str:
        return "nomic-embed-text"

    @property
    def dimension(self) -> int:
        return 768

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * 768 for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [0.0] * 768

    async def health_check(self) -> None:
        if self.fail:
            raise EmbeddingTransientError("Ollama unreachable")


async def test_health_degraded_when_core_ok_and_inference_disabled(
    app_bundle: TestAppBundle,
) -> None:
    resp = await app_bundle.client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    deps = body["dependencies"]
    assert deps["postgres"]["status"] == "ok"
    assert deps["redis"]["status"] == "ok"
    assert deps["s3"]["status"] == "ok"
    assert deps["qdrant"]["status"] == "disabled"
    assert deps["llm"]["status"] == "disabled"
    assert deps["embeddings"]["status"] == "disabled"
    assert deps["reranker"]["status"] == "disabled"


async def test_health_503_when_core_dependency_unavailable(
    app_bundle: TestAppBundle,
) -> None:
    app_bundle.blob_store.fail_health = True
    resp = await app_bundle.client.get("/api/v1/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unhealthy"
    assert body["dependencies"]["s3"]["status"] == "unavailable"


async def test_query_stub_returns_503_model_unavailable_and_validates_payload(
    app_bundle: TestAppBundle,
) -> None:
    resp = await app_bundle.client.post(
        "/api/v1/query",
        json={
            "query": "What is the retention window?",
            "collection_id": "default",
            "stream": False,
        },
    )
    assert resp.status_code == 503
    assert resp.json()["code"] == "MODEL_UNAVAILABLE"

    bad = await app_bundle.client.post("/api/v1/query", json={"query": ""})
    assert bad.status_code == 422
    assert bad.json()["code"] == "VALIDATION_ERROR"


async def test_health_reports_live_qdrant_and_embeddings_ok_with_latency(
    app_bundle: TestAppBundle,
) -> None:
    app_bundle.vector_cleanup.enabled = True
    app_bundle.app.state.health_service.embedding_provider = _StubHealthEmbedder(fail=False)

    resp = await app_bundle.client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"  # llm & reranker still disabled until Change 05
    deps = body["dependencies"]
    assert deps["qdrant"]["status"] == "ok"
    assert deps["qdrant"]["latency_ms"] is not None
    assert deps["embeddings"]["status"] == "ok"
    assert deps["embeddings"]["latency_ms"] is not None


async def test_health_returns_503_when_configured_embeddings_or_qdrant_unavailable(
    app_bundle: TestAppBundle,
) -> None:
    app_bundle.vector_cleanup.enabled = True
    app_bundle.app.state.health_service.embedding_provider = _StubHealthEmbedder(fail=True)

    resp = await app_bundle.client.get("/api/v1/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unhealthy"
    assert body["dependencies"]["embeddings"]["status"] == "unavailable"
    assert body["dependencies"]["qdrant"]["status"] == "ok"

    app_bundle.app.state.health_service.embedding_provider = _StubHealthEmbedder(fail=False)
    app_bundle.vector_cleanup.fail_health = True
    resp2 = await app_bundle.client.get("/api/v1/health")
    assert resp2.status_code == 503
    assert resp2.json()["dependencies"]["qdrant"]["status"] == "unavailable"


async def test_health_reaches_full_ok_and_handles_llm_and_reranker_states(
    app_bundle: TestAppBundle,
) -> None:
    hs = app_bundle.app.state.health_service
    app_bundle.vector_cleanup.enabled = True
    hs.embedding_provider = _StubHealthEmbedder(fail=False)
    hs.llm_provider = _StubHealthLLM(fail=False)
    hs.reranker = _StubHealthReranker(fail=False)

    resp_ok = await app_bundle.client.get("/api/v1/health")
    assert resp_ok.status_code == 200
    body_ok = resp_ok.json()
    assert body_ok["status"] == "ok"
    for dep_name in ("postgres", "redis", "s3", "qdrant", "llm", "embeddings", "reranker"):
        assert body_ok["dependencies"][dep_name]["status"] == "ok"

    # Optional reranker failing degrades to 200 degraded (non-fatal)
    hs.reranker = _StubHealthReranker(fail=True)
    resp_deg = await app_bundle.client.get("/api/v1/health")
    assert resp_deg.status_code == 200
    assert resp_deg.json()["status"] == "degraded"
    assert resp_deg.json()["dependencies"]["reranker"]["status"] == "degraded"

    # Configured LLM failing returns 503 unhealthy
    hs.reranker = _StubHealthReranker(fail=False)
    hs.llm_provider = _StubHealthLLM(fail=True)
    resp_unhealthy = await app_bundle.client.get("/api/v1/health")
    assert resp_unhealthy.status_code == 503
    assert resp_unhealthy.json()["status"] == "unhealthy"
    assert resp_unhealthy.json()["dependencies"]["llm"]["status"] == "unavailable"
