"""RerankerProvider adapters: NoopReranker, local CPU FlashRankReranker, and HTTP Infinity/TEI."""

from __future__ import annotations

import asyncio
import importlib.util
from dataclasses import replace
from typing import Any

import httpx

from app.core.exceptions import ModelUnavailableError
from app.core.logging import logger
from app.ports.vector_store import RetrievedChunk


class NoopReranker:
    """Zero-dependency passthrough preserving Qdrant RRF ranking in lightweight CPU mode."""

    @property
    def is_enabled(self) -> bool:
        return False

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
    ) -> list[RetrievedChunk]:
        _ = query
        return list(candidates[: max(0, top_k)])

    async def health_check(self) -> None:
        return None


class FlashRankReranker:
    """Local CPU ONNX cross-encoder reranker via optional `flashrank` dependency."""

    def __init__(
        self,
        *,
        model_name: str = "ms-marco-MultiBERT-L-12",
        cache_dir: str | None = None,
        fallback_to_noop: bool = True,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir or None
        self._fallback_to_noop = fallback_to_noop
        self._ranker: Any | None = None
        self._init_lock = asyncio.Lock()

    @property
    def cache_dir(self) -> str | None:
        return self._cache_dir

    @property
    def is_enabled(self) -> bool:
        return True

    async def _ensure_ranker(self) -> Any | None:
        if self._ranker is not None:
            return self._ranker

        async with self._init_lock:
            if self._ranker is not None:
                return self._ranker

            def _load() -> Any:
                from flashrank import Ranker

                if self._cache_dir:
                    return Ranker(model_name=self._model_name, cache_dir=self._cache_dir)
                return Ranker(model_name=self._model_name)

            try:
                self._ranker = await asyncio.to_thread(_load)
                logger.info("flashrank_reranker_loaded", model=self._model_name)
                return self._ranker
            except ImportError as exc:
                if not self._fallback_to_noop:
                    raise ModelUnavailableError(
                        "FlashRank reranker is enabled but 'flashrank' package is not installed."
                    ) from exc
                logger.warning(
                    "flashrank_unavailable_falling_back_to_rrf",
                    model=self._model_name,
                )
                return None

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
    ) -> list[RetrievedChunk]:
        if not candidates or top_k <= 0:
            return []

        ranker = await self._ensure_ranker()
        if ranker is None:
            return list(candidates[:top_k])

        def _score_sync() -> list[RetrievedChunk]:
            from flashrank import RerankRequest

            passages = [
                {"id": idx, "text": chunk.contextualized_text}
                for idx, chunk in enumerate(candidates)
            ]
            raw_results = ranker.rerank(RerankRequest(query=query, passages=passages))
            scored: list[RetrievedChunk] = []
            for item in raw_results:
                idx = int(item["id"])
                if 0 <= idx < len(candidates):
                    scored.append(replace(candidates[idx], score=float(item["score"])))
            scored.sort(key=lambda c: c.score, reverse=True)
            return scored[:top_k]

        return await asyncio.to_thread(_score_sync)

    async def health_check(self) -> None:
        if self._ranker is not None:
            return None
        if importlib.util.find_spec("flashrank") is None:
            raise ModelUnavailableError("FlashRank package is not installed.")


class HttpRerankerProvider:
    """Remote HTTP reranker adapter supporting Infinity, Cohere-style, and HuggingFace TEI APIs."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str = "BAAI/bge-reranker-v2-m3",
        api_key: str = "",
        timeout_seconds: float = 15.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not base_url or not base_url.strip():
            raise ValueError("reranker base_url must not be empty.")
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)

    @property
    def is_enabled(self) -> bool:
        return True

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
    ) -> list[RetrievedChunk]:
        if not candidates or top_k <= 0:
            return []

        url = f"{self._base_url}/rerank"
        payload: dict[str, Any] = {
            "model": self._model,
            "query": query,
            "documents": [c.contextualized_text for c in candidates],
            "top_n": min(top_k, len(candidates)),
        }
        try:
            response = await self._client.post(
                url,
                json=payload,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
            raise ModelUnavailableError(f"Reranker request failed at {url}: {exc}") from exc

        if response.status_code >= 400:
            raise ModelUnavailableError(
                f"Reranker server returned HTTP {response.status_code}: {response.text[:300]}"
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ModelUnavailableError(f"Reranker returned invalid JSON: {exc}") from exc

        raw_items: Any = data.get("results") if isinstance(data, dict) else data
        if not isinstance(raw_items, list):
            raise ModelUnavailableError("Reranker response missing results list.")

        scored: list[RetrievedChunk] = []
        for entry in raw_items:
            if not isinstance(entry, dict) or "index" not in entry:
                continue
            idx = int(entry["index"])
            raw_score = entry.get("relevance_score")
            if raw_score is None:
                raw_score = entry.get("score")
            score_val = float(raw_score) if raw_score is not None else 0.0
            if 0 <= idx < len(candidates):
                scored.append(replace(candidates[idx], score=score_val))

        scored.sort(key=lambda c: c.score, reverse=True)
        return scored[:top_k]

    async def health_check(self) -> None:
        url = f"{self._base_url}/health"
        try:
            response = await self._client.get(
                url,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
            if response.status_code == 404:
                response = await self._client.get(
                    f"{self._base_url}/models",
                    headers=self._headers(),
                    timeout=self._timeout_seconds,
                )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
            raise ModelUnavailableError(f"Reranker health check failed: {exc}") from exc

        if response.status_code >= 400:
            raise ModelUnavailableError(
                f"Reranker health check returned HTTP {response.status_code}."
            )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()
