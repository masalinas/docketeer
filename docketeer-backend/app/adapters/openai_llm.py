"""OpenAI-compatible LLMProvider adapter for Ollama, vLLM, and LiteLLM Proxy."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any, Literal

import httpx

from app.core.exceptions import ModelUnavailableError, RateLimitedError
from app.ports.llm import ChatMessage, LLMResult, LLMStreamChunk


def _normalize_finish_reason(raw: Any) -> Literal["stop", "length"]:
    return "length" if str(raw) == "length" else "stop"


def _extract_usage(raw_usage: Any) -> tuple[int | None, int | None, int | None]:
    if not isinstance(raw_usage, dict):
        return None, None, None
    pt = raw_usage.get("prompt_tokens")
    ct = raw_usage.get("completion_tokens")
    tt = raw_usage.get("total_tokens")
    return (
        int(pt) if pt is not None else None,
        int(ct) if ct is not None else None,
        int(tt) if tt is not None else None,
    )


class OpenAICompatibleLLMProvider:
    """Async OpenAI-compatible `/chat/completions` client supporting sync and SSE streaming."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str = "qwen2.5:3b",
        api_key: str = "ollama",
        timeout_seconds: float = 120.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not base_url or not base_url.strip():
            raise ValueError("llm base_url must not be empty.")
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)

    @property
    def model_name(self) -> str:
        return self._model

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    @staticmethod
    def _serialize_messages(messages: list[ChatMessage]) -> list[dict[str, str]]:
        return [{"role": m.role, "content": m.content} for m in messages]

    async def generate(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResult:
        url = f"{self._base_url}/chat/completions"
        body: dict[str, Any] = {
            "model": self._model,
            "messages": self._serialize_messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        try:
            response = await self._client.post(
                url,
                json=body,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
            raise ModelUnavailableError(f"LLM request failed at {url}: {exc}") from exc

        if response.status_code == 429:
            raise RateLimitedError(f"LLM provider rate-limited request: {response.text[:300]}")
        if response.status_code >= 400:
            raise ModelUnavailableError(
                f"LLM provider returned HTTP {response.status_code}: {response.text[:300]}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ModelUnavailableError(f"LLM provider returned invalid JSON: {exc}") from exc

        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            raise ModelUnavailableError("LLM response missing 'choices' entries.")

        first = choices[0]
        message_obj = first.get("message") if isinstance(first, dict) else None
        content = message_obj.get("content") if isinstance(message_obj, dict) else None
        if not isinstance(content, str):
            raise ModelUnavailableError("LLM response choice missing 'message.content' string.")

        prompt_tokens, completion_tokens, total_tokens = _extract_usage(payload.get("usage"))
        return LLMResult(
            text=content,
            model=str(payload.get("model") or self._model),
            finish_reason=_normalize_finish_reason(first.get("finish_reason")),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> AsyncIterator[LLMStreamChunk]:
        url = f"{self._base_url}/chat/completions"
        body: dict[str, Any] = {
            "model": self._model,
            "messages": self._serialize_messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        try:
            async with self._client.stream(
                "POST",
                url,
                json=body,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            ) as response:
                if response.status_code == 429:
                    raw = (await response.aread()).decode("utf-8", errors="replace")[:300]
                    raise RateLimitedError(f"LLM provider rate-limited stream: {raw}")
                if response.status_code >= 400:
                    raw = (await response.aread()).decode("utf-8", errors="replace")[:300]
                    raise ModelUnavailableError(
                        f"LLM streaming returned HTTP {response.status_code}: {raw}"
                    )

                async for raw_line in response.aiter_lines():
                    line = raw_line.strip()
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk_json = json.loads(data_str)
                    except ValueError:
                        continue

                    if not isinstance(chunk_json, dict):
                        continue

                    delta_text = ""
                    finish_reason: Literal["stop", "length"] | None = None
                    choices = chunk_json.get("choices")
                    if isinstance(choices, list) and choices:
                        first = choices[0]
                        if isinstance(first, dict):
                            delta_obj = first.get("delta")
                            if isinstance(delta_obj, dict) and isinstance(
                                delta_obj.get("content"), str
                            ):
                                delta_text = delta_obj["content"]
                            if first.get("finish_reason") is not None:
                                finish_reason = _normalize_finish_reason(first["finish_reason"])

                    prompt_tokens, completion_tokens, total_tokens = _extract_usage(
                        chunk_json.get("usage")
                    )
                    if (
                        delta_text
                        or finish_reason is not None
                        or prompt_tokens is not None
                        or completion_tokens is not None
                        or total_tokens is not None
                    ):
                        yield LLMStreamChunk(
                            delta=delta_text,
                            finish_reason=finish_reason,
                            prompt_tokens=prompt_tokens,
                            completion_tokens=completion_tokens,
                            total_tokens=total_tokens,
                        )
        except (RateLimitedError, ModelUnavailableError):
            raise
        except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
            raise ModelUnavailableError(f"LLM stream interrupted at {url}: {exc}") from exc

    async def health_check(self) -> None:
        url = f"{self._base_url}/models"
        try:
            response = await self._client.get(
                url,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
            raise ModelUnavailableError(f"LLM health check failed at {url}: {exc}") from exc

        if response.status_code >= 400:
            raise ModelUnavailableError(
                f"LLM health check at {url} returned HTTP {response.status_code}."
            )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()
