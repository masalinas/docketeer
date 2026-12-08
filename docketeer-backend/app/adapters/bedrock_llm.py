"""AWS Bedrock LLMProvider adapter using the model-agnostic Converse and ConverseStream APIs."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Literal

import aioboto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.exceptions import ModelUnavailableError, RateLimitedError
from app.ports.llm import ChatMessage, LLMResult, LLMStreamChunk

_THROTTLE_CODES: frozenset[str] = frozenset(
    {"ThrottlingException", "TooManyRequestsException", "ModelTimeoutException"}
)


def _normalize_stop_reason(raw: Any) -> Literal["stop", "length"]:
    return "length" if str(raw) == "max_tokens" else "stop"


def _split_bedrock_messages(
    messages: list[ChatMessage],
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    system_blocks: list[dict[str, str]] = []
    converse_messages: list[dict[str, Any]] = []
    for msg in messages:
        if msg.role == "system":
            system_blocks.append({"text": msg.content})
        else:
            converse_messages.append({"role": msg.role, "content": [{"text": msg.content}]})
    return system_blocks, converse_messages


def _extract_usage(raw_usage: Any) -> tuple[int | None, int | None, int | None]:
    if not isinstance(raw_usage, dict):
        return None, None, None
    in_tok = raw_usage.get("inputTokens")
    out_tok = raw_usage.get("outputTokens")
    tot_tok = raw_usage.get("totalTokens")
    return (
        int(in_tok) if in_tok is not None else None,
        int(out_tok) if out_tok is not None else None,
        int(tot_tok) if tot_tok is not None else None,
    )


def _map_client_error(exc: ClientError, context: str) -> RateLimitedError | ModelUnavailableError:
    err = exc.response.get("Error", {})
    code = str(err.get("Code", ""))
    msg = str(err.get("Message", str(exc)))
    if code in {"ThrottlingException", "TooManyRequestsException"}:
        return RateLimitedError(f"AWS Bedrock throttled {context}: {msg}")
    return ModelUnavailableError(f"AWS Bedrock {context} failed ({code or 'ClientError'}): {msg}")


class BedrockLLMProvider:
    """Hexagonal LLMProvider backed by AWS Bedrock Converse API (IAM / IRSA / Pod Identity)."""

    def __init__(
        self,
        *,
        model: str = "anthropic.claude-3-5-sonnet-20241022-v2:0",
        region: str = "us-east-1",
        endpoint_url: str | None = None,
        timeout_seconds: float = 120.0,
        session: Any | None = None,
    ) -> None:
        self._model = model
        self._region = region
        self._endpoint_url = endpoint_url or None
        self._session: Any = session or aioboto3.Session()
        self._boto_config = Config(
            connect_timeout=10,
            read_timeout=max(10, int(timeout_seconds)),
            retries={"max_attempts": 2, "mode": "standard"},
        )

    @property
    def model_name(self) -> str:
        return self._model

    def _client_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "region_name": self._region,
            "config": self._boto_config,
        }
        if self._endpoint_url:
            kwargs["endpoint_url"] = self._endpoint_url
        return kwargs

    async def generate(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResult:
        system_blocks, converse_messages = _split_bedrock_messages(messages)
        req: dict[str, Any] = {
            "modelId": self._model,
            "messages": converse_messages,
            "inferenceConfig": {
                "temperature": temperature,
                "maxTokens": max_tokens,
            },
        }
        if system_blocks:
            req["system"] = system_blocks

        try:
            async with self._session.client("bedrock-runtime", **self._client_kwargs()) as client:
                response = await client.converse(**req)
        except ClientError as exc:
            raise _map_client_error(exc, "converse") from exc
        except (BotoCoreError, TimeoutError, ConnectionError, OSError) as exc:
            raise ModelUnavailableError(f"AWS Bedrock converse failed: {exc}") from exc

        output = response.get("output") if isinstance(response, dict) else None
        msg_obj = output.get("message") if isinstance(output, dict) else None
        content_blocks = msg_obj.get("content") if isinstance(msg_obj, dict) else None
        if not isinstance(content_blocks, list):
            raise ModelUnavailableError("AWS Bedrock converse response missing message content.")

        text_parts = [
            str(block["text"])
            for block in content_blocks
            if isinstance(block, dict) and "text" in block
        ]
        prompt_tokens, completion_tokens, total_tokens = _extract_usage(response.get("usage"))
        return LLMResult(
            text="".join(text_parts),
            model=self._model,
            finish_reason=_normalize_stop_reason(response.get("stopReason")),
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
        system_blocks, converse_messages = _split_bedrock_messages(messages)
        req: dict[str, Any] = {
            "modelId": self._model,
            "messages": converse_messages,
            "inferenceConfig": {
                "temperature": temperature,
                "maxTokens": max_tokens,
            },
        }
        if system_blocks:
            req["system"] = system_blocks

        try:
            async with self._session.client("bedrock-runtime", **self._client_kwargs()) as client:
                response = await client.converse_stream(**req)
                stream = response.get("stream")
                if stream is None:
                    raise ModelUnavailableError("AWS Bedrock converse_stream missing stream body.")

                async for event in stream:
                    if not isinstance(event, dict):
                        continue

                    if "contentBlockDelta" in event:
                        delta = event["contentBlockDelta"].get("delta", {})
                        text = delta.get("text")
                        if isinstance(text, str) and text:
                            yield LLMStreamChunk(delta=text)
                    elif "messageStop" in event:
                        stop_reason = _normalize_stop_reason(event["messageStop"].get("stopReason"))
                        yield LLMStreamChunk(finish_reason=stop_reason)
                    elif "metadata" in event:
                        pt, ct, tt = _extract_usage(event["metadata"].get("usage"))
                        if pt is not None or ct is not None or tt is not None:
                            yield LLMStreamChunk(
                                prompt_tokens=pt,
                                completion_tokens=ct,
                                total_tokens=tt,
                            )
        except (RateLimitedError, ModelUnavailableError):
            raise
        except ClientError as exc:
            raise _map_client_error(exc, "converse_stream") from exc
        except (BotoCoreError, TimeoutError, ConnectionError, OSError) as exc:
            raise ModelUnavailableError(f"AWS Bedrock converse_stream interrupted: {exc}") from exc

    async def health_check(self) -> None:
        """Verify AWS credentials and regional Bedrock control-plane reachability."""
        try:
            async with self._session.client("bedrock", **self._client_kwargs()) as client:
                await client.list_foundation_models(byOutputModality="TEXT")
        except ClientError as exc:
            raise _map_client_error(exc, "health_check") from exc
        except (BotoCoreError, TimeoutError, ConnectionError, OSError) as exc:
            raise ModelUnavailableError(f"AWS Bedrock health check failed: {exc}") from exc
