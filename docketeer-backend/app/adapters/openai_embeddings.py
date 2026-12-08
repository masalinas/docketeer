"""OpenAI-compatible and native Ollama dense embedding provider adapter."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

import httpx

from app.core.exceptions import EmbeddingFailedError, EmbeddingTransientError


class OpenAICompatibleEmbeddingProvider:
    """Batched async dense embedding client for Ollama, Infinity, TEI, vLLM, and LiteLLM."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str = "nomic-embed-text",
        dimension: int = 768,
        provider: Literal["openai_compatible", "ollama"] = "openai_compatible",
        api_key: str = "ollama",
        batch_size: int = 32,
        concurrency: int = 2,
        timeout_seconds: float = 60.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not base_url or not base_url.strip():
            raise ValueError("embedding base_url must not be empty.")
        if dimension < 1:
            raise ValueError("embedding dimension must be >= 1.")
        if batch_size < 1:
            raise ValueError("embedding batch_size must be >= 1.")
        if concurrency < 1:
            raise ValueError("embedding concurrency must be >= 1.")

        self._base_url = base_url.rstrip("/")
        self._model = model
        self._dimension = dimension
        self._provider = provider
        self._api_key = api_key
        self._batch_size = batch_size
        self._timeout_seconds = timeout_seconds
        self._semaphore = asyncio.Semaphore(concurrency)
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimension(self) -> int:
        return self._dimension

    def _auth_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed texts in bounded concurrent micro-batches preserving exact input order."""
        if not texts:
            return []

        batches = [texts[i : i + self._batch_size] for i in range(0, len(texts), self._batch_size)]
        results = await asyncio.gather(*(self._embed_batch(batch) for batch in batches))
        merged: list[list[float]] = []
        for batch_vectors in results:
            merged.extend(batch_vectors)
        return merged

    async def embed_query(self, text: str) -> list[float]:
        """Embed a single query string."""
        vectors = await self.embed_documents([text])
        return vectors[0]

    async def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        async with self._semaphore:
            if self._provider == "ollama":
                url = f"{self._base_url}/api/embed"
                headers = {"Content-Type": "application/json"}
                body: dict[str, Any] = {"model": self._model, "input": batch}
            else:
                url = f"{self._base_url}/embeddings"
                headers = self._auth_headers()
                body = {"model": self._model, "input": batch}

            try:
                response = await self._client.post(
                    url,
                    json=body,
                    headers=headers,
                    timeout=self._timeout_seconds,
                )
            except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
                raise EmbeddingTransientError(
                    f"Embedding server network/timeout error at {url}: {exc}"
                ) from exc

            if response.status_code == 429 or response.status_code >= 500:
                raise EmbeddingTransientError(
                    f"Embedding server transient HTTP {response.status_code}: {response.text[:300]}"
                )
            if response.status_code >= 400:
                raise EmbeddingFailedError(
                    f"Embedding server rejected request with HTTP {response.status_code}: "
                    f"{response.text[:300]}"
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise EmbeddingFailedError(
                    f"Embedding server returned invalid JSON: {exc}"
                ) from exc

            vectors = self._extract_vectors(payload)
            return self._validate_vectors(vectors, expected_count=len(batch))

    def _extract_vectors(self, payload: Any) -> list[list[float]]:
        if not isinstance(payload, dict):
            raise EmbeddingFailedError("Embedding response payload must be a JSON object.")

        if self._provider == "ollama":
            raw_embeddings = payload.get("embeddings")
            if not isinstance(raw_embeddings, list):
                raise EmbeddingFailedError("Ollama /api/embed response missing 'embeddings' list.")
            vectors: list[list[float]] = []
            for item in raw_embeddings:
                if not isinstance(item, list):
                    raise EmbeddingFailedError("Ollama embedding item must be a list of floats.")
                vectors.append([float(v) for v in item])
            return vectors

        raw_data = payload.get("data")
        if not isinstance(raw_data, list):
            raise EmbeddingFailedError(
                "OpenAI-compatible /embeddings response missing 'data' list."
            )

        indexed: list[tuple[int, list[float]]] = []
        for pos, item in enumerate(raw_data):
            if not isinstance(item, dict) or not isinstance(item.get("embedding"), list):
                raise EmbeddingFailedError(
                    "OpenAI-compatible /embeddings entry missing 'embedding' list."
                )
            idx = int(item.get("index", pos))
            indexed.append((idx, [float(v) for v in item["embedding"]]))

        indexed.sort(key=lambda pair: pair[0])
        return [vec for _, vec in indexed]

    def _validate_vectors(
        self, vectors: list[list[float]], *, expected_count: int
    ) -> list[list[float]]:
        if len(vectors) != expected_count:
            raise EmbeddingFailedError(
                f"Embedding vector count mismatch: expected {expected_count}, got {len(vectors)}."
            )
        for idx, vec in enumerate(vectors):
            if len(vec) != self._dimension:
                raise EmbeddingFailedError(
                    f"Embedding dimension mismatch at index {idx} for model '{self._model}': "
                    f"expected {self._dimension}, got {len(vec)}."
                )
        return vectors

    async def health_check(self) -> None:
        """Probe upstream embedding server health via lightweight models/tags endpoint."""
        if self._provider == "ollama":
            url = f"{self._base_url}/api/tags"
            headers: dict[str, str] = {}
        else:
            url = f"{self._base_url}/models"
            headers = self._auth_headers()

        try:
            response = await self._client.get(
                url,
                headers=headers,
                timeout=self._timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
            raise EmbeddingTransientError(f"Embedding health check failed at {url}: {exc}") from exc

        if response.status_code >= 400:
            raise EmbeddingTransientError(
                f"Embedding health check at {url} returned HTTP {response.status_code}."
            )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()
