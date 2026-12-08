"""Hexagonal LLMProvider port and structured chat generation models."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class ChatMessage:
    """Single chat message passed to an LLM provider."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMResult:
    """Completed synchronous LLM response with optional token usage telemetry."""

    text: str
    model: str
    finish_reason: Literal["stop", "length"] = "stop"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class LLMStreamChunk:
    """Incremental streaming token delta or terminal finish/usage event."""

    delta: str = ""
    finish_reason: Literal["stop", "length"] | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class LLMProvider(Protocol):
    """Port abstracting LLM chat completion (Ollama, vLLM, LiteLLM, AWS Bedrock)."""

    @property
    def model_name(self) -> str:
        """Configured LLM model identifier."""
        ...

    async def generate(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResult:
        """Run a synchronous non-streaming chat completion."""
        ...

    def stream(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> AsyncIterator[LLMStreamChunk]:
        """Stream incremental token deltas and terminal finish/usage telemetry."""
        ...

    async def health_check(self) -> None:
        """Verify reachability of the upstream LLM inference server."""
        ...
