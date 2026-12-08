"""Local CPU BM25 sparse encoder using FastEmbed with deterministic hash_bm25 fallback."""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
from collections import Counter
from typing import Any, Literal

from app.core.logging import logger
from app.ports.embeddings import SparseVector

_TOKEN_REGEX = re.compile(r"[^\W_]+", flags=re.UNICODE)
_HASH_VOCAB_MASK = 0x3FFFFFFF  # 30-bit unsigned index space for Qdrant sparse vectors

_STOPWORDS: frozenset[str] = frozenset(
    {
        # English
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "he",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "was",
        "were",
        "will",
        "with",
        # Spanish
        "al",
        "con",
        "de",
        "del",
        "el",
        "en",
        "es",
        "la",
        "las",
        "lo",
        "los",
        "para",
        "por",
        "que",
        "se",
        "su",
        "un",
        "una",
        "y",
    }
)


def _hash_token(token: str) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, "big") & _HASH_VOCAB_MASK


def _encode_hash_bm25(text: str) -> SparseVector:
    """Deterministic pure-Python BM25 term-frequency sparse encoding paired with Qdrant IDF."""
    raw_tokens = _TOKEN_REGEX.findall(text.lower())
    if not raw_tokens:
        stripped = text.strip()
        if not stripped:
            return SparseVector(indices=[], values=[])
        return SparseVector(indices=[_hash_token(stripped)], values=[1.0])

    filtered = [tok for tok in raw_tokens if tok not in _STOPWORDS]
    tokens = filtered if filtered else raw_tokens

    bucket_counts: Counter[int] = Counter()
    for tok in tokens:
        bucket_counts[_hash_token(tok)] += 1

    sorted_items = sorted(bucket_counts.items(), key=lambda pair: pair[0])
    indices = [idx for idx, _ in sorted_items]
    values = [round(1.0 + math.log(tf), 6) for _, tf in sorted_items]
    return SparseVector(indices=indices, values=values)


class FastEmbedSparseEncoder:
    """Local CPU sparse lexical encoder supporting FastEmbed (`Qdrant/bm25`) and `hash_bm25`."""

    def __init__(
        self,
        *,
        mode: Literal["fastembed", "hash_bm25"] = "fastembed",
        model_name: str = "Qdrant/bm25",
        fallback_to_hash: bool = True,
    ) -> None:
        self._mode: Literal["fastembed", "hash_bm25"] = mode
        self._model_name = model_name
        self._fallback_to_hash = fallback_to_hash
        self._model: Any | None = None
        self._init_lock = asyncio.Lock()

    @property
    def effective_mode(self) -> Literal["fastembed", "hash_bm25"]:
        return self._mode

    async def _ensure_fastembed_model(self) -> Any | None:
        if self._mode != "fastembed":
            return None
        if self._model is not None:
            return self._model

        async with self._init_lock:
            if self._model is not None:
                return self._model
            if self._mode != "fastembed":
                return None

            def _load() -> Any:
                from fastembed import SparseTextEmbedding

                return SparseTextEmbedding(model_name=self._model_name)

            try:
                self._model = await asyncio.to_thread(_load)
                logger.info("fastembed_sparse_model_loaded", model=self._model_name)
                return self._model
            except ImportError:
                if not self._fallback_to_hash:
                    raise
                logger.warning(
                    "fastembed_unavailable_falling_back_to_hash_bm25",
                    model=self._model_name,
                )
                self._mode = "hash_bm25"
                return None

    async def encode_documents(self, texts: list[str]) -> list[SparseVector]:
        """Encode document chunk texts into sparse vectors on CPU."""
        if not texts:
            return []

        model = await self._ensure_fastembed_model()
        if model is None:
            return [_encode_hash_bm25(text) for text in texts]

        def _embed_sync() -> list[SparseVector]:
            raw_vectors = list(model.embed(texts))
            return [self._normalize_fastembed_vector(vec) for vec in raw_vectors]

        return await asyncio.to_thread(_embed_sync)

    async def encode_query(self, text: str) -> SparseVector:
        """Encode a query string into a sparse vector on CPU."""
        model = await self._ensure_fastembed_model()
        if model is None:
            return _encode_hash_bm25(text)

        def _query_sync() -> SparseVector:
            raw_vectors = list(model.query_embed(text))
            if not raw_vectors:
                return SparseVector(indices=[], values=[])
            return self._normalize_fastembed_vector(raw_vectors[0])

        return await asyncio.to_thread(_query_sync)

    @staticmethod
    def _normalize_fastembed_vector(raw_vec: Any) -> SparseVector:
        raw_indices = [int(i) for i in raw_vec.indices]
        raw_values = [float(v) for v in raw_vec.values]
        if not raw_indices:
            return SparseVector(indices=[], values=[])
        pairs = sorted(zip(raw_indices, raw_values, strict=True), key=lambda pair: pair[0])
        return SparseVector(
            indices=[idx for idx, _ in pairs],
            values=[val for _, val in pairs],
        )
