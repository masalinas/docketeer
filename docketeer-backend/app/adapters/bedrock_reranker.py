"""AWS Bedrock RerankerProvider adapter using `bedrock-agent-runtime` Rerank API."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import aioboto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.exceptions import ModelUnavailableError
from app.ports.vector_store import RetrievedChunk


def build_bedrock_model_arn(model_id: str, region: str) -> str:
    """Resolve a Bedrock model ID into a foundation-model ARN if not already an ARN."""
    if model_id.startswith("arn:"):
        return model_id
    return f"arn:aws:bedrock:{region}::foundation-model/{model_id}"


class BedrockRerankerProvider:
    """Hexagonal RerankerProvider backed by AWS Bedrock Agent Runtime `rerank`."""

    def __init__(
        self,
        *,
        model: str = "cohere.rerank-v3-5:0",
        region: str = "us-east-1",
        endpoint_url: str | None = None,
        timeout_seconds: float = 15.0,
        session: Any | None = None,
    ) -> None:
        self._model = model
        self._region = region
        self._endpoint_url = endpoint_url or None
        self._model_arn = build_bedrock_model_arn(model, region)
        self._session: Any = session or aioboto3.Session()
        self._boto_config = Config(
            connect_timeout=5,
            read_timeout=max(5, int(timeout_seconds)),
            retries={"max_attempts": 2, "mode": "standard"},
        )

    @property
    def is_enabled(self) -> bool:
        return True

    @property
    def model_arn(self) -> str:
        return self._model_arn

    def _client_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "region_name": self._region,
            "config": self._boto_config,
        }
        if self._endpoint_url:
            kwargs["endpoint_url"] = self._endpoint_url
        return kwargs

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
    ) -> list[RetrievedChunk]:
        if not candidates or top_k <= 0:
            return []

        sources = [
            {
                "type": "INLINE",
                "inlineDocumentSource": {
                    "type": "TEXT",
                    "textDocument": {"text": chunk.contextualized_text},
                },
            }
            for chunk in candidates
        ]
        request_body = {
            "queries": [{"type": "TEXT", "textQuery": {"text": query}}],
            "sources": sources,
            "rerankingConfiguration": {
                "type": "BEDROCK_RERANKING_MODEL",
                "bedrockRerankingConfiguration": {
                    "modelConfiguration": {"modelArn": self._model_arn},
                    "numberOfResults": min(top_k, len(candidates)),
                },
            },
        }

        try:
            async with self._session.client(
                "bedrock-agent-runtime", **self._client_kwargs()
            ) as client:
                response = await client.rerank(**request_body)
        except (ClientError, BotoCoreError, TimeoutError, ConnectionError, OSError) as exc:
            raise ModelUnavailableError(f"AWS Bedrock rerank failed: {exc}") from exc

        raw_results = response.get("results", []) if isinstance(response, dict) else []
        scored: list[RetrievedChunk] = []
        for item in raw_results:
            if not isinstance(item, dict) or "index" not in item:
                continue
            idx = int(item["index"])
            raw_score = item.get("relevanceScore")
            score_val = float(raw_score) if raw_score is not None else 0.0
            if 0 <= idx < len(candidates):
                scored.append(replace(candidates[idx], score=score_val))

        scored.sort(key=lambda c: c.score, reverse=True)
        return scored[:top_k]

    async def health_check(self) -> None:
        try:
            async with self._session.client("bedrock", **self._client_kwargs()) as client:
                await client.list_foundation_models()
        except (ClientError, BotoCoreError, TimeoutError, ConnectionError, OSError) as exc:
            raise ModelUnavailableError(f"AWS Bedrock reranker health check failed: {exc}") from exc
