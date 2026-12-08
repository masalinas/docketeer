"""Mocked unit tests for AWS Bedrock LLM, Embedding, and Reranker adapters."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from app.adapters.bedrock_embeddings import BedrockEmbeddingProvider
from app.adapters.bedrock_llm import BedrockLLMProvider
from app.adapters.bedrock_reranker import BedrockRerankerProvider, build_bedrock_model_arn
from app.core.exceptions import (
    EmbeddingFailedError,
    EmbeddingTransientError,
    ModelUnavailableError,
    RateLimitedError,
)
from app.ports.llm import ChatMessage
from app.ports.vector_store import RetrievedChunk


def _client_error(code: str, message: str = "err", http_status: int = 400) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": message},
            "ResponseMetadata": {"HTTPStatusCode": http_status},
        },
        "BedrockOp",
    )


class _FakeSession:
    def __init__(self, clients: dict[str, Any]) -> None:
        self._clients = clients

    @asynccontextmanager
    async def client(self, service_name: str, **kwargs: Any) -> AsyncIterator[Any]:
        _ = kwargs
        yield self._clients[service_name]


@pytest.mark.asyncio
async def test_bedrock_llm_converse_and_stream_and_error_mapping() -> None:
    seen_converse_reqs: list[dict[str, Any]] = []

    class FakeBedrockRuntime:
        def __init__(self) -> None:
            self.error: Exception | None = None

        async def converse(self, **kwargs: Any) -> dict[str, Any]:
            if self.error is not None:
                raise self.error
            seen_converse_reqs.append(kwargs)
            return {
                "output": {
                    "message": {
                        "role": "assistant",
                        "content": [{"text": "Retention window is 90 days [1]."}],
                    }
                },
                "stopReason": "end_turn",
                "usage": {"inputTokens": 42, "outputTokens": 9, "totalTokens": 51},
            }

        async def converse_stream(self, **kwargs: Any) -> dict[str, Any]:
            if self.error is not None:
                raise self.error

            async def _gen() -> AsyncIterator[dict[str, Any]]:
                yield {"contentBlockDelta": {"delta": {"text": "Retention "}}}
                yield {"contentBlockDelta": {"delta": {"text": "is 90 days [1]."}}}
                yield {"messageStop": {"stopReason": "max_tokens"}}
                yield {
                    "metadata": {"usage": {"inputTokens": 40, "outputTokens": 7, "totalTokens": 47}}
                }

            return {"stream": _gen()}

    class FakeBedrockControl:
        async def list_foundation_models(self, **kwargs: Any) -> dict[str, Any]:
            return {"modelSummaries": []}

    runtime = FakeBedrockRuntime()
    session = _FakeSession({"bedrock-runtime": runtime, "bedrock": FakeBedrockControl()})
    provider = BedrockLLMProvider(
        model="anthropic.claude-3-5-sonnet-20241022-v2:0",
        region="eu-west-1",
        session=session,
    )

    messages = [
        ChatMessage(role="system", content="Be grounded."),
        ChatMessage(role="user", content="What is retention?"),
    ]
    res = await provider.generate(messages, temperature=0.2, max_tokens=512)
    assert res.text == "Retention window is 90 days [1]."
    assert res.finish_reason == "stop"
    assert res.total_tokens == 51
    assert seen_converse_reqs[0]["system"] == [{"text": "Be grounded."}]
    assert seen_converse_reqs[0]["messages"] == [
        {"role": "user", "content": [{"text": "What is retention?"}]}
    ]

    streamed = [c async for c in provider.stream(messages)]
    assert "".join(c.delta for c in streamed) == "Retention is 90 days [1]."
    assert any(c.finish_reason == "length" for c in streamed)
    assert any(c.total_tokens == 47 for c in streamed)
    await provider.health_check()

    # Throttling -> 429 RateLimitedError
    runtime.error = _client_error("ThrottlingException", "Slow down", 429)
    with pytest.raises(RateLimitedError):
        await provider.generate(messages)

    # Service error -> 503 ModelUnavailableError
    runtime.error = _client_error("ServiceUnavailableException", "Down", 503)
    with pytest.raises(ModelUnavailableError):
        async for _ in provider.stream(messages):
            pass


@pytest.mark.asyncio
async def test_bedrock_embeddings_titan_and_cohere_and_validation() -> None:
    seen_bodies: list[dict[str, Any]] = []

    class FakeBedrockRuntime:
        def __init__(self, mode: str = "titan", dim: int = 4) -> None:
            self.mode = mode
            self.dim = dim
            self.error: Exception | None = None

        async def invoke_model(self, **kwargs: Any) -> dict[str, Any]:
            if self.error is not None:
                raise self.error
            body = json.loads(kwargs["body"].decode("utf-8"))
            seen_bodies.append(body)
            if self.mode == "titan":
                payload = {"embedding": [float(len(body["inputText"]))] + [0.1] * (self.dim - 1)}
            else:
                payload = {
                    "embeddings": [[float(len(t))] + [0.2] * (self.dim - 1) for t in body["texts"]]
                }
            return {"body": json.dumps(payload).encode("utf-8")}

    class FakeBedrockControl:
        async def list_foundation_models(self, **kwargs: Any) -> dict[str, Any]:
            return {"modelSummaries": []}

    # Titan Embed v2 happy path
    titan_rt = FakeBedrockRuntime(mode="titan", dim=4)
    titan = BedrockEmbeddingProvider(
        model="amazon.titan-embed-text-v2:0",
        dimension=4,
        session=_FakeSession({"bedrock-runtime": titan_rt, "bedrock": FakeBedrockControl()}),
    )
    vecs = await titan.embed_documents(["aa", "bbbb"])
    assert [v[0] for v in vecs] == [2.0, 4.0]
    assert seen_bodies[0]["dimensions"] == 4
    assert seen_bodies[0]["normalize"] is True
    await titan.health_check()

    # Cohere Embed happy path (search_document vs search_query)
    cohere_rt = FakeBedrockRuntime(mode="cohere", dim=4)
    cohere = BedrockEmbeddingProvider(
        model="cohere.embed-multilingual-v3",
        dimension=4,
        session=_FakeSession({"bedrock-runtime": cohere_rt, "bedrock": FakeBedrockControl()}),
    )
    seen_bodies.clear()
    c_docs = await cohere.embed_documents(["doc1", "doc22"])
    c_query = await cohere.embed_query("q")
    assert [v[0] for v in c_docs] == [4.0, 5.0]
    assert c_query[0] == 1.0
    assert seen_bodies[0]["input_type"] == "search_document"
    assert seen_bodies[1]["input_type"] == "search_query"

    # Dimension mismatch -> permanent EmbeddingFailedError
    bad_dim_rt = FakeBedrockRuntime(mode="titan", dim=3)
    bad_titan = BedrockEmbeddingProvider(
        model="amazon.titan-embed-text-v2:0",
        dimension=4,
        session=_FakeSession({"bedrock-runtime": bad_dim_rt}),
    )
    with pytest.raises(EmbeddingFailedError, match="dimension mismatch"):
        await bad_titan.embed_query("hi")

    # Throttling -> transient EmbeddingTransientError
    titan_rt.error = _client_error("ThrottlingException", "Rate exceeded", 429)
    with pytest.raises(EmbeddingTransientError):
        await titan.embed_query("hi")


@pytest.mark.asyncio
async def test_bedrock_reranker_scores_and_resolves_arn() -> None:
    assert (
        build_bedrock_model_arn("cohere.rerank-v3-5:0", "us-west-2")
        == "arn:aws:bedrock:us-west-2::foundation-model/cohere.rerank-v3-5:0"
    )
    assert build_bedrock_model_arn(
        "arn:aws:bedrock:us-east-1::foundation-model/custom", "us-west-2"
    ) == ("arn:aws:bedrock:us-east-1::foundation-model/custom")

    seen_req: dict[str, Any] = {}

    class FakeAgentRuntime:
        async def rerank(self, **kwargs: Any) -> dict[str, Any]:
            seen_req.update(kwargs)
            return {
                "results": [
                    {"index": 2, "relevanceScore": 0.96},
                    {"index": 0, "relevanceScore": 0.52},
                ]
            }

    class FakeBedrockControl:
        async def list_foundation_models(self, **kwargs: Any) -> dict[str, Any]:
            return {"modelSummaries": []}

    reranker = BedrockRerankerProvider(
        model="cohere.rerank-v3-5:0",
        region="us-east-1",
        session=_FakeSession(
            {"bedrock-agent-runtime": FakeAgentRuntime(), "bedrock": FakeBedrockControl()}
        ),
    )

    doc_id = uuid4()
    candidates = [
        RetrievedChunk(
            document_id=doc_id,
            collection_id="legal",
            chunk_index=i,
            filename="msa.pdf",
            page_number=i + 1,
            section=f"Sec {i}",
            text=f"Body {i}",
            contextualized_text=f"Sec {i}\nBody {i}",
            score=0.1,
        )
        for i in range(3)
    ]
    top = await reranker.rerank(query="termination", candidates=candidates, top_k=2)
    assert [c.chunk_index for c in top] == [2, 0]
    assert top[0].score == pytest.approx(0.96)
    assert (
        seen_req["rerankingConfiguration"]["bedrockRerankingConfiguration"]["modelConfiguration"][
            "modelArn"
        ]
        == "arn:aws:bedrock:us-east-1::foundation-model/cohere.rerank-v3-5:0"
    )
    await reranker.health_check()
