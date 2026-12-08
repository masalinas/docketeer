"""Full-platform E2E test: Upload -> worker-parse -> worker-embed -> Qdrant hybrid RRF -> POST /query (JSON & SSE) -> DELETE."""

from __future__ import annotations

import json

import httpx

from app.adapters.docling_parser import DoclingParser
from app.adapters.openai_embeddings import OpenAICompatibleEmbeddingProvider
from app.adapters.openai_llm import OpenAICompatibleLLMProvider
from app.adapters.qdrant_store import QdrantVectorStore
from app.adapters.redis_queue import RedisStreamQueue
from app.adapters.rerankers import NoopReranker
from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.core import constants
from app.services.rag_query import NO_RESULTS_ANSWER
from app.workers.base import StreamWorker, StreamWorkerConfig
from app.workers.embed_processor import EmbedJobProcessor
from app.workers.parse_processor import ParseJobProcessor
from tests.conftest import TestAppBundle
from tests.test_api_query import _parse_sse_frames
from tests.test_qdrant_store import FakeAsyncQdrantClient


def _text_to_4d(text: str) -> list[float]:
    lower = text.lower()
    return [
        1.0 if "termination" in lower or "notice" in lower else 0.1,
        1.0 if "confidential" in lower or "nda" in lower else 0.1,
        1.0 if "invoice" in lower or "budget" in lower else 0.1,
        0.5,
    ]


async def test_full_rag_platform_upload_parse_embed_query_json_sse_and_delete(
    app_bundle: TestAppBundle,
) -> None:
    # 1. Create two isolated collections: legal & finance
    assert (
        await app_bundle.client.post(
            "/api/v1/collections",
            json={"collection_id": "legal", "name": "Legal Contracts"},
        )
    ).status_code == 201
    assert (
        await app_bundle.client.post(
            "/api/v1/collections",
            json={"collection_id": "finance", "name": "Finance Ops"},
        )
    ).status_code == 201

    # 2. Upload 2 legal documents and 1 finance document
    up_legal = await app_bundle.client.post(
        "/api/v1/documents",
        files=[
            (
                "files",
                (
                    "msa.md",
                    b"# Master Services Agreement\n\nEither party may trigger termination with 30 days written notice.\n",
                    "text/markdown",
                ),
            ),
            (
                "files",
                (
                    "nda.md",
                    b"# Mutual NDA\n\nConfidential obligations remain binding for 5 years after signing.\n",
                    "text/markdown",
                ),
            ),
        ],
        data={"collection_id": "legal"},
    )
    assert up_legal.status_code == 202
    msa_doc_id = up_legal.json()["items"][0]["document_id"]
    nda_doc_id = up_legal.json()["items"][1]["document_id"]

    up_finance = await app_bundle.client.post(
        "/api/v1/documents",
        files=[
            (
                "files",
                (
                    "budget.md",
                    b"# Q4 Budget\n\nVendor invoice payment notice is 30 days net from receipt.\n",
                    "text/markdown",
                ),
            )
        ],
        data={"collection_id": "finance"},
    )
    assert up_finance.status_code == 202

    # 3. Run Pool 1 (worker-parse) over all 3 uploaded documents
    queue = RedisStreamQueue(app_bundle.redis)
    parse_worker = StreamWorker(
        redis=app_bundle.redis,
        config=StreamWorkerConfig(
            stream_name=constants.STREAM_PARSE,
            dead_letter_stream=constants.STREAM_PARSE_DEAD,
            group_name=constants.GROUP_PARSE_WORKERS,
            lock_prefix=constants.LOCK_PREFIX_PARSE,
            concurrency=1,
            batch_size=10,
            block_ms=50,
        ),
        handler=ParseJobProcessor(
            redis=app_bundle.redis,
            session_factory=app_bundle.session_factory,
            blob_store=app_bundle.blob_store,
            queue=queue,
            event_bus=app_bundle.event_bus,
            parser=DoclingParser(ocr_mode="auto", chunk_max_tokens=256),
        ).process,
        consumer_name="rag-e2e-parse",
    )
    await parse_worker.ensure_group()
    assert await parse_worker.read_once() == 3
    await parse_worker.wait_in_flight()

    # 4. Wire OpenAI-compatible mock Ollama server (embeddings + chat completions sync & SSE)
    async def mock_ollama_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if request.url.path == "/v1/embeddings":
            inputs = body["input"]
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"index": idx, "embedding": _text_to_4d(text)}
                        for idx, text in enumerate(inputs)
                    ]
                },
            )
        if request.url.path == "/v1/chat/completions":
            if body.get("stream"):
                sse = (
                    'data: {"choices":[{"delta":{"content":"Confidentiality lasts "},"finish_reason":null}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"5 years [1]."},"finish_reason":null}]}\n\n'
                    'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":40,"completion_tokens":6,"total_tokens":46}}\n\n'
                    "data: [DONE]\n\n"
                )
                return httpx.Response(
                    200,
                    content=sse.encode("utf-8"),
                    headers={"Content-Type": "text/event-stream"},
                )
            return httpx.Response(
                200,
                json={
                    "model": "qwen2.5:3b",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Termination requires 30 days written notice [1].",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 55, "completion_tokens": 9, "total_tokens": 64},
                },
            )
        return httpx.Response(404)

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(mock_ollama_handler))
    embedder = OpenAICompatibleEmbeddingProvider(
        base_url="http://mock-ollama/v1",
        model="nomic-embed-text",
        dimension=4,
        client=mock_http,
    )
    llm = OpenAICompatibleLLMProvider(
        base_url="http://mock-ollama/v1",
        model="qwen2.5:3b",
        client=mock_http,
    )
    sparse_encoder = FastEmbedSparseEncoder(mode="hash_bm25")
    fake_qdrant = FakeAsyncQdrantClient()
    vector_store = QdrantVectorStore(
        qdrant_url="http://qdrant:6333",
        model_name="nomic-embed-text",
        dimension=4,
        alias_name="chunks_active",
        client=fake_qdrant,
    )

    # Wire live adapters into API services
    app_bundle.app.state.ingestion_service.vector_cleanup = vector_store
    rag_svc = app_bundle.app.state.rag_query_service
    rag_svc.vector_store = vector_store
    rag_svc.embedding_provider = embedder
    rag_svc.sparse_encoder = sparse_encoder
    rag_svc.reranker = NoopReranker()
    rag_svc.llm_provider = llm

    # 5. Run Pool 2 (worker-embed) over all 3 documents
    embed_worker = StreamWorker(
        redis=app_bundle.redis,
        config=StreamWorkerConfig(
            stream_name=constants.STREAM_EMBED,
            dead_letter_stream=constants.STREAM_EMBED_DEAD,
            group_name=constants.GROUP_EMBED_WORKERS,
            lock_prefix=constants.LOCK_PREFIX_EMBED,
            concurrency=1,
            batch_size=10,
            block_ms=50,
        ),
        handler=EmbedJobProcessor(
            redis=app_bundle.redis,
            session_factory=app_bundle.session_factory,
            blob_store=app_bundle.blob_store,
            event_bus=app_bundle.event_bus,
            embedding_provider=embedder,
            sparse_encoder=sparse_encoder,
            vector_store=vector_store,
        ).process,
        consumer_name="rag-e2e-embed",
    )

    try:
        await embed_worker.ensure_group()
        assert await embed_worker.read_once() == 3
        await embed_worker.wait_in_flight()

        # 6. Synchronous JSON query scoped to "legal" -> verifies zero leakage from "finance"
        json_resp = await app_bundle.client.post(
            "/api/v1/query",
            json={
                "query": "How many days written notice for termination?",
                "collection_id": "legal",
                "top_k": 4,
                "stream": False,
            },
        )
        assert json_resp.status_code == 200
        jbody = json_resp.json()
        assert jbody["answer"] == "Termination requires 30 days written notice [1]."
        assert jbody["model"] == "qwen2.5:3b"
        assert jbody["usage"]["total_tokens"] == 64
        source_filenames = [s["filename"] for s in jbody["sources"]]
        assert source_filenames[0] == "msa.md"
        assert "budget.md" not in source_filenames  # strict collection isolation

        # 7. Streaming SSE query scoped strictly to document_ids=[nda_doc_id]
        sse_resp = await app_bundle.client.post(
            "/api/v1/query",
            json={
                "query": "How long do confidentiality obligations last?",
                "collection_id": "legal",
                "document_ids": [nda_doc_id],
                "top_k": 4,
                "stream": True,
            },
        )
        assert sse_resp.status_code == 200
        frames = _parse_sse_frames(sse_resp.text)
        assert [ev for ev, _ in frames] == ["sources", "token", "token", "done"]
        streamed_sources = frames[0][1]["sources"]
        assert isinstance(streamed_sources, list) and len(streamed_sources) == 1
        assert streamed_sources[0]["document_id"] == nda_doc_id
        assert streamed_sources[0]["filename"] == "nda.md"
        assert "".join(str(d["delta"]) for ev, d in frames if ev == "token") == (
            "Confidentiality lasts 5 years [1]."
        )
        assert frames[-1][1]["finish_reason"] == "stop"

        # 8. DELETE msa_doc_id purges S3, Postgres, and Qdrant -> scoped query returns zero-hit fallback
        del_resp = await app_bundle.client.delete(f"/api/v1/documents/{msa_doc_id}")
        assert del_resp.status_code == 204
        assert (
            await app_bundle.blob_store.get_object(constants.parsed_chunks_key(msa_doc_id)) is None
        )

        after_del_query = await app_bundle.client.post(
            "/api/v1/query",
            json={
                "query": "What is termination notice?",
                "collection_id": "legal",
                "document_ids": [msa_doc_id],
                "stream": False,
            },
        )
        assert after_del_query.status_code == 200
        assert after_del_query.json()["sources"] == []
        assert after_del_query.json()["answer"] == NO_RESULTS_ANSWER
    finally:
        await mock_http.aclose()
