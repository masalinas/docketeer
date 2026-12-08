"""Unit tests for OpenAICompatibleLLMProvider (sync, SSE streaming, error mapping, health)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.adapters.openai_llm import OpenAICompatibleLLMProvider
from app.core.exceptions import ModelUnavailableError, RateLimitedError
from app.ports.llm import ChatMessage


@pytest.mark.asyncio
async def test_llm_generate_sync_parses_answer_and_usage() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer ollama"
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "qwen2.5:3b"
        assert body["stream"] is False
        assert len(body["messages"]) == 2
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:3b",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "Retention is 90 days [1]."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 8,
                    "total_tokens": 128,
                },
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleLLMProvider(
        base_url="http://ollama:11434/v1",
        model="qwen2.5:3b",
        client=client,
    )
    res = await provider.generate(
        [
            ChatMessage(role="system", content="Answer with citations."),
            ChatMessage(role="user", content="What is retention?"),
        ]
    )
    assert res.text == "Retention is 90 days [1]."
    assert res.finish_reason == "stop"
    assert res.prompt_tokens == 120
    assert res.completion_tokens == 8
    assert res.total_tokens == 128
    await client.aclose()


@pytest.mark.asyncio
async def test_llm_stream_yields_deltas_finish_reason_and_usage() -> None:
    sse_payload = (
        'data: {"choices":[{"delta":{"content":"Retention "},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{"content":"is 90 days [1]."},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":50,"completion_tokens":6,"total_tokens":56}}\n\n'
        "data: [DONE]\n\n"
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is True
        return httpx.Response(
            200,
            content=sse_payload.encode("utf-8"),
            headers={"Content-Type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleLLMProvider(
        base_url="http://ollama:11434/v1",
        model="qwen2.5:3b",
        client=client,
    )

    chunks = [
        chunk
        async for chunk in provider.stream([ChatMessage(role="user", content="What is retention?")])
    ]
    assert "".join(c.delta for c in chunks) == "Retention is 90 days [1]."
    assert chunks[-1].finish_reason == "stop"
    assert chunks[-1].total_tokens == 56
    await client.aclose()


@pytest.mark.asyncio
async def test_llm_error_mapping_and_health_check() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:3b"}]})
        if request.headers.get("Authorization") == "Bearer rate-limited":
            return httpx.Response(429, text="too many requests")
        return httpx.Response(503, text="backend unavailable")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    p_rl = OpenAICompatibleLLMProvider(
        base_url="http://mock/v1", api_key="rate-limited", client=client
    )
    p_503 = OpenAICompatibleLLMProvider(base_url="http://mock/v1", api_key="down", client=client)

    await p_rl.health_check()
    with pytest.raises(RateLimitedError):
        await p_rl.generate([ChatMessage(role="user", content="hi")])

    with pytest.raises(ModelUnavailableError):
        await p_503.generate([ChatMessage(role="user", content="hi")])

    with pytest.raises(ModelUnavailableError):
        async for _ in p_503.stream([ChatMessage(role="user", content="hi")]):
            pass

    await client.aclose()


@pytest.mark.asyncio
async def test_llm_timeout_raises_model_unavailable() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("llm timeout")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleLLMProvider(base_url="http://mock/v1", client=client)
    with pytest.raises(ModelUnavailableError):
        await provider.generate([ChatMessage(role="user", content="hi")])
    await client.aclose()
