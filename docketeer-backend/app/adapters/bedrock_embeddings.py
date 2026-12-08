"""AWS Bedrock EmbeddingProvider adapter supporting Titan Embed Text v2 and Cohere Embed."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import aioboto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.exceptions import EmbeddingFailedError, EmbeddingTransientError

_TRANSIENT_AWS_CODES: frozenset[str] = frozenset(
    {
        "ThrottlingException",
        "TooManyRequestsException",
        "ServiceUnavailableException",
        "InternalServerException",
        "ModelTimeoutException",
    }
)


def _classify_bedrock_embed_error(
    exc: ClientError,
) -> EmbeddingTransientError | EmbeddingFailedError:
    err = exc.response.get("Error", {})
    code = str(err.get("Code", ""))
    msg = str(err.get("Message", str(exc)))
    status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 500))
    if code in _TRANSIENT_AWS_CODES or status == 429 or status >= 500:
        return EmbeddingTransientError(f"AWS Bedrock embedding transient error ({code}): {msg}")
    return EmbeddingFailedError(f"AWS Bedrock embedding rejected request ({code}): {msg}")


async def _read_response_body(body: Any) -> bytes:
    read_fn = getattr(body, "read", None)
    if callable(read_fn):
        result = read_fn()
        if asyncio.iscoroutine(result):
            return bytes(await result)
        return bytes(result)
    if isinstance(body, (bytes, bytearray)):
        return bytes(body)
    return str(body).encode("utf-8")


class BedrockEmbeddingProvider:
    """Hexagonal EmbeddingProvider backed by AWS Bedrock `invoke_model`."""

    def __init__(
        self,
        *,
        model: str = "amazon.titan-embed-text-v2:0",
        dimension: int = 1024,
        region: str = "us-east-1",
        endpoint_url: str | None = None,
        batch_size: int = 32,
        concurrency: int = 4,
        timeout_seconds: float = 60.0,
        session: Any | None = None,
    ) -> None:
        if dimension < 1:
            raise ValueError("embedding dimension must be >= 1.")
        self._model = model
        self._dimension = dimension
        self._region = region
        self._endpoint_url = endpoint_url or None
        self._batch_size = max(1, min(96, batch_size))
        self._semaphore = asyncio.Semaphore(max(1, concurrency))
        self._session: Any = session or aioboto3.Session()
        self._boto_config = Config(
            connect_timeout=10,
            read_timeout=max(10, int(timeout_seconds)),
            retries={"max_attempts": 2, "mode": "standard"},
        )

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def _is_cohere(self) -> bool:
        return self._model.lower().startswith("cohere.embed")

    def _client_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "region_name": self._region,
            "config": self._boto_config,
        }
        if self._endpoint_url:
            kwargs["endpoint_url"] = self._endpoint_url
        return kwargs

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._is_cohere:
            batches = [
                texts[i : i + self._batch_size] for i in range(0, len(texts), self._batch_size)
            ]
            batch_results = await asyncio.gather(
                *(self._embed_cohere_batch(b, input_type="search_document") for b in batches)
            )
            merged: list[list[float]] = []
            for batch_vecs in batch_results:
                merged.extend(batch_vecs)
            return merged

        vectors = await asyncio.gather(*(self._embed_titan_single(t) for t in texts))
        return list(vectors)

    async def embed_query(self, text: str) -> list[float]:
        if self._is_cohere:
            vecs = await self._embed_cohere_batch([text], input_type="search_query")
            return vecs[0]
        return await self._embed_titan_single(text)

    async def _invoke_json(self, body_dict: dict[str, Any]) -> dict[str, Any]:
        async with self._semaphore:
            try:
                async with self._session.client(
                    "bedrock-runtime", **self._client_kwargs()
                ) as client:
                    response = await client.invoke_model(
                        modelId=self._model,
                        contentType="application/json",
                        accept="application/json",
                        body=json.dumps(body_dict).encode("utf-8"),
                    )
                    raw_bytes = await _read_response_body(response.get("body", b""))
            except ClientError as exc:
                raise _classify_bedrock_embed_error(exc) from exc
            except (BotoCoreError, TimeoutError, ConnectionError, OSError) as exc:
                raise EmbeddingTransientError(f"AWS Bedrock invoke_model failed: {exc}") from exc

            try:
                payload = json.loads(raw_bytes.decode("utf-8"))
            except ValueError as exc:
                raise EmbeddingFailedError(
                    f"AWS Bedrock returned invalid JSON for '{self._model}': {exc}"
                ) from exc
            if not isinstance(payload, dict):
                raise EmbeddingFailedError("AWS Bedrock embedding response must be a JSON object.")
            return payload

    async def _embed_titan_single(self, text: str) -> list[float]:
        body: dict[str, Any] = {"inputText": text}
        if "v2" in self._model.lower():
            body["dimensions"] = self._dimension
            body["normalize"] = True
        payload = await self._invoke_json(body)
        raw_vec = payload.get("embedding")
        if not isinstance(raw_vec, list):
            raise EmbeddingFailedError("Titan embedding response missing 'embedding' list.")
        vec = [float(v) for v in raw_vec]
        self._validate_dimension(vec)
        return vec

    async def _embed_cohere_batch(self, batch: list[str], *, input_type: str) -> list[list[float]]:
        payload = await self._invoke_json({"texts": batch, "input_type": input_type})
        raw_embeddings = payload.get("embeddings")
        if not isinstance(raw_embeddings, list):
            raise EmbeddingFailedError("Cohere embedding response missing 'embeddings' list.")
        if len(raw_embeddings) != len(batch):
            raise EmbeddingFailedError(
                f"Cohere embedding count mismatch: expected {len(batch)}, got {len(raw_embeddings)}."
            )
        vectors: list[list[float]] = []
        for item in raw_embeddings:
            if not isinstance(item, list):
                raise EmbeddingFailedError("Cohere embedding item must be a float list.")
            vec = [float(v) for v in item]
            self._validate_dimension(vec)
            vectors.append(vec)
        return vectors

    def _validate_dimension(self, vector: list[float]) -> None:
        if len(vector) != self._dimension:
            raise EmbeddingFailedError(
                f"Embedding dimension mismatch for Bedrock model '{self._model}': "
                f"expected {self._dimension}, got {len(vector)}."
            )

    async def health_check(self) -> None:
        try:
            async with self._session.client("bedrock", **self._client_kwargs()) as client:
                await client.list_foundation_models(byOutputModality="EMBEDDING")
        except ClientError as exc:
            raise _classify_bedrock_embed_error(exc) from exc
        except (BotoCoreError, TimeoutError, ConnectionError, OSError) as exc:
            raise EmbeddingTransientError(
                f"AWS Bedrock embedding health check failed: {exc}"
            ) from exc
