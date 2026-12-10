"""Grounded RAG query orchestration service: hybrid retrieval, reranking, and JSON/SSE generation."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import (
    ChatNotFoundError,
    CollectionNotFoundError,
    DocketeerError,
    EmbeddingFailedError,
    EmbeddingTransientError,
    ModelUnavailableError,
    VectorStoreUnavailableError,
)
from app.core.logging import logger
from app.db.repositories import ChatRepository, CollectionRepository
from app.models.common import Error, ErrorCode
from app.models.query import (
    QueryDoneEvent,
    QueryErrorEvent,
    QueryRequest,
    QueryResponse,
    QuerySourcesEvent,
    QueryTokenEvent,
    QueryUsage,
    SourceCitation,
)
from app.ports.embeddings import EmbeddingProvider, SparseEncoder
from app.ports.llm import ChatMessage, LLMProvider
from app.ports.reranker import RerankerProvider
from app.ports.vector_store import RetrievedChunk, VectorStore

NO_RESULTS_ANSWER = (
    "No relevant information was found in the selected documents to answer this question."
)

SYSTEM_PROMPT = (
    "You are Docketeer, a private document question-answering assistant. "
    "Answer the user's question strictly using the numbered context excerpts provided below. "
    "Cite supporting excerpts inline using square brackets such as [1] or [2]. "
    "If the provided excerpts do not contain enough information to answer, say so clearly "
    "and do not invent facts or citations."
)


def _truncate_excerpt(text: str, max_chars: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max(1, max_chars - 3)].rstrip() + "..."


def _chunk_to_citation(chunk: RetrievedChunk, *, max_excerpt_chars: int) -> SourceCitation:
    return SourceCitation(
        document_id=chunk.document_id,
        filename=chunk.filename,
        page_number=chunk.page_number,
        section=chunk.section,
        excerpt=_truncate_excerpt(chunk.text, max_excerpt_chars),
        score=round(float(chunk.score), 6),
        chunk_index=chunk.chunk_index,
    )


def build_rag_messages(
    *,
    query: str,
    chunks: list[RetrievedChunk],
    history: list[tuple[Literal["user", "assistant"], str]],
) -> list[ChatMessage]:
    """Assemble grounded system + history + numbered-context user messages."""
    messages: list[ChatMessage] = [ChatMessage(role="system", content=SYSTEM_PROMPT)]
    for role, content in history:
        messages.append(ChatMessage(role=role, content=content))

    context_blocks: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        meta_parts = [chunk.filename]
        if chunk.page_number is not None:
            meta_parts.append(f"p.{chunk.page_number}")
        if chunk.section:
            meta_parts.append(chunk.section)
        header = f"[{idx}] ({', '.join(meta_parts)})"
        context_blocks.append(f"{header}\n{chunk.contextualized_text}")

    context_section = "\n\n".join(context_blocks)
    user_prompt = f"Context excerpts:\n{context_section}\n\nQuestion:\n{query}"
    messages.append(ChatMessage(role="user", content=user_prompt))
    return messages


@dataclass(frozen=True)
class PreparedRagQuery:
    """Validated and retrieved RAG query ready for synchronous or streaming LLM generation."""

    query_id: UUID
    started_at: float
    sources: list[SourceCitation]
    messages: list[ChatMessage]
    llm_provider: LLMProvider
    chat_id: UUID | None = None


class RagQueryService:
    """Orchestrates collection validation, hybrid RRF search, reranking, and LLM generation."""

    def __init__(
        self,
        *,
        settings: Settings,
        vector_store: VectorStore | None,
        embedding_provider: EmbeddingProvider | None,
        sparse_encoder: SparseEncoder,
        reranker: RerankerProvider,
        llm_provider: LLMProvider | None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.settings = settings
        self.vector_store = vector_store
        self.embedding_provider = embedding_provider
        self.sparse_encoder = sparse_encoder
        self.reranker = reranker
        self.llm_provider = llm_provider
        self.session_factory = session_factory

    async def _persist_assistant_message(
        self,
        *,
        chat_id: UUID | None,
        content: str,
        sources: list[SourceCitation],
        model: str | None,
        usage: QueryUsage | None = None,
        error: Error | None = None,
        session: AsyncSession | None = None,
    ) -> None:
        if chat_id is None:
            return
        if session is not None:
            await ChatRepository(session).append_message(
                chat_id,
                role="assistant",
                content=content,
                sources=sources,
                model=model,
                usage=usage,
                error=error,
            )
            return
        if self.session_factory is None:
            return
        async with self.session_factory() as db_session:
            await ChatRepository(db_session).append_message(
                chat_id,
                role="assistant",
                content=content,
                sources=sources,
                model=model,
                usage=usage,
                error=error,
            )

    async def prepare_query(
        self,
        session: AsyncSession,
        payload: QueryRequest,
    ) -> PreparedRagQuery:
        """Validate collection/chat & dependencies, run hybrid retrieval + reranking before streaming."""
        started_at = time.perf_counter()
        query_id = uuid4()

        if not await CollectionRepository(session).exists(payload.collection_id):
            raise CollectionNotFoundError(
                f"Collection '{payload.collection_id}' does not exist.",
                details={"collection_id": payload.collection_id},
            )

        chat_repo = ChatRepository(session)
        if payload.chat_id is not None:
            chat_row = await chat_repo.get_by_id(payload.chat_id)
            if chat_row is None or chat_row.collection_id != payload.collection_id:
                raise ChatNotFoundError(
                    f"Chat '{payload.chat_id}' was not found in collection '{payload.collection_id}'.",
                    details={
                        "chat_id": str(payload.chat_id),
                        "collection_id": payload.collection_id,
                    },
                )

        if self.llm_provider is None:
            raise ModelUnavailableError(
                "LLM provider is not configured (set LLM_BASE_URL).",
                details={"dependency": "llm"},
            )
        if self.embedding_provider is None:
            raise ModelUnavailableError(
                "Embedding provider is not configured (set EMBEDDING_BASE_URL).",
                details={"dependency": "embeddings"},
            )
        if self.vector_store is None:
            raise VectorStoreUnavailableError(
                "Vector store is not configured (set QDRANT_URL).",
                details={"dependency": "qdrant"},
            )

        try:
            dense_vector, sparse_vector = await asyncio.gather(
                self.embedding_provider.embed_query(payload.query),
                self.sparse_encoder.encode_query(payload.query),
            )
        except EmbeddingTransientError:
            raise
        except EmbeddingFailedError as exc:
            raise EmbeddingTransientError(exc.message) from exc

        candidate_limit = min(
            self.settings.rag_max_candidates,
            max(payload.top_k * self.settings.rag_retrieval_oversample_factor, payload.top_k),
        )
        candidates = await self.vector_store.hybrid_search(
            dense_vector=dense_vector,
            sparse_vector=sparse_vector,
            collection_id=payload.collection_id,
            document_ids=payload.document_ids,
            limit=candidate_limit,
        )

        final_chunks: list[RetrievedChunk]
        if candidates and self.reranker.is_enabled:
            try:
                final_chunks = await self.reranker.rerank(
                    query=payload.query,
                    candidates=candidates,
                    top_k=payload.top_k,
                )
            except Exception as exc:
                if not self.settings.reranker_fallback_on_error:
                    raise ModelUnavailableError(f"Reranker failed: {exc}") from exc
                logger.warning(
                    "rag_reranker_failed_falling_back_to_rrf",
                    query_id=str(query_id),
                    error=str(exc),
                )
                final_chunks = candidates[: payload.top_k]
        else:
            final_chunks = candidates[: payload.top_k]

        sources = [
            _chunk_to_citation(chunk, max_excerpt_chars=self.settings.rag_excerpt_max_chars)
            for chunk in final_chunks
        ]
        if payload.history:
            history_pairs: list[tuple[Literal["user", "assistant"], str]] = [
                (turn.role, turn.content) for turn in payload.history
            ]
        elif payload.chat_id is not None:
            history_pairs = await chat_repo.get_recent_history(payload.chat_id, max_turns=20)
        else:
            history_pairs = []

        if payload.chat_id is not None:
            await chat_repo.append_message(
                payload.chat_id,
                role="user",
                content=payload.query,
                auto_title_from_content=True,
            )

        messages = (
            build_rag_messages(query=payload.query, chunks=final_chunks, history=history_pairs)
            if final_chunks
            else []
        )
        return PreparedRagQuery(
            query_id=query_id,
            started_at=started_at,
            sources=sources,
            messages=messages,
            llm_provider=self.llm_provider,
            chat_id=payload.chat_id,
        )

    async def execute_sync(
        self,
        session: AsyncSession,
        payload: QueryRequest,
    ) -> QueryResponse:
        """Execute a complete non-streaming RAG query returning QueryResponse."""
        prepared = await self.prepare_query(session, payload)
        if not prepared.sources:
            latency_ms = int((time.perf_counter() - prepared.started_at) * 1000)
            usage = QueryUsage(latency_ms=latency_ms)
            await self._persist_assistant_message(
                chat_id=prepared.chat_id,
                content=NO_RESULTS_ANSWER,
                sources=[],
                model=prepared.llm_provider.model_name,
                usage=usage,
                session=session,
            )
            return QueryResponse(
                query_id=prepared.query_id,
                answer=NO_RESULTS_ANSWER,
                sources=[],
                model=prepared.llm_provider.model_name,
                usage=usage,
            )

        result = await prepared.llm_provider.generate(
            prepared.messages,
            temperature=self.settings.llm_temperature,
            max_tokens=self.settings.llm_max_tokens,
        )
        latency_ms = int((time.perf_counter() - prepared.started_at) * 1000)
        usage = QueryUsage(
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
            latency_ms=latency_ms,
        )
        await self._persist_assistant_message(
            chat_id=prepared.chat_id,
            content=result.text,
            sources=prepared.sources,
            model=result.model,
            usage=usage,
            session=session,
        )
        return QueryResponse(
            query_id=prepared.query_id,
            answer=result.text,
            sources=prepared.sources,
            model=result.model,
            usage=usage,
        )

    async def stream_events(
        self,
        prepared: PreparedRagQuery,
    ) -> AsyncIterator[dict[str, str]]:
        """Yield ordered SSE event dicts (`sources`, `token`*, `done` or `error`)."""
        yield {
            "event": "sources",
            "data": QuerySourcesEvent(
                query_id=prepared.query_id,
                sources=prepared.sources,
            ).model_dump_json(),
        }

        if not prepared.sources:
            yield {
                "event": "token",
                "data": QueryTokenEvent(delta=NO_RESULTS_ANSWER, index=0).model_dump_json(),
            }
            latency_ms = int((time.perf_counter() - prepared.started_at) * 1000)
            usage = QueryUsage(latency_ms=latency_ms)
            await self._persist_assistant_message(
                chat_id=prepared.chat_id,
                content=NO_RESULTS_ANSWER,
                sources=[],
                model=prepared.llm_provider.model_name,
                usage=usage,
            )
            yield {
                "event": "done",
                "data": QueryDoneEvent(
                    query_id=prepared.query_id,
                    finish_reason="stop",
                    model=prepared.llm_provider.model_name,
                    usage=usage,
                ).model_dump_json(),
            }
            return

        token_index = 0
        deltas: list[str] = []
        finish_reason: Literal["stop", "length"] = "stop"
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        total_tokens: int | None = None
        persisted = False

        try:
            async for chunk in prepared.llm_provider.stream(
                prepared.messages,
                temperature=self.settings.llm_temperature,
                max_tokens=self.settings.llm_max_tokens,
            ):
                if chunk.delta:
                    deltas.append(chunk.delta)
                    yield {
                        "event": "token",
                        "data": QueryTokenEvent(
                            delta=chunk.delta,
                            index=token_index,
                        ).model_dump_json(),
                    }
                    token_index += 1
                if chunk.finish_reason is not None:
                    finish_reason = chunk.finish_reason
                if chunk.prompt_tokens is not None:
                    prompt_tokens = chunk.prompt_tokens
                if chunk.completion_tokens is not None:
                    completion_tokens = chunk.completion_tokens
                if chunk.total_tokens is not None:
                    total_tokens = chunk.total_tokens

            latency_ms = int((time.perf_counter() - prepared.started_at) * 1000)
            usage = QueryUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
            )
            await self._persist_assistant_message(
                chat_id=prepared.chat_id,
                content="".join(deltas),
                sources=prepared.sources,
                model=prepared.llm_provider.model_name,
                usage=usage,
            )
            persisted = True
            yield {
                "event": "done",
                "data": QueryDoneEvent(
                    query_id=prepared.query_id,
                    finish_reason=finish_reason,
                    model=prepared.llm_provider.model_name,
                    usage=usage,
                ).model_dump_json(),
            }
            return
        except DocketeerError as exc:
            logger.warning(
                "rag_stream_domain_error",
                query_id=str(prepared.query_id),
                code=exc.code.value,
                error=exc.message,
            )
            err_model = exc.to_error_model()
            await self._persist_assistant_message(
                chat_id=prepared.chat_id,
                content="".join(deltas),
                sources=prepared.sources,
                model=prepared.llm_provider.model_name,
                error=err_model,
            )
            persisted = True
            yield {
                "event": "error",
                "data": QueryErrorEvent(error=err_model).model_dump_json(),
            }
            return
        except Exception as exc:
            logger.exception("rag_stream_unexpected_error", query_id=str(prepared.query_id))
            err = Error(
                code=ErrorCode.MODEL_UNAVAILABLE,
                message=f"LLM stream failed: {exc}",
            )
            await self._persist_assistant_message(
                chat_id=prepared.chat_id,
                content="".join(deltas),
                sources=prepared.sources,
                model=prepared.llm_provider.model_name,
                error=err,
            )
            persisted = True
            yield {
                "event": "error",
                "data": QueryErrorEvent(error=err).model_dump_json(),
            }
            return
        finally:
            if not persisted and prepared.chat_id is not None and deltas:
                try:
                    await asyncio.shield(
                        self._persist_assistant_message(
                            chat_id=prepared.chat_id,
                            content="".join(deltas),
                            sources=prepared.sources,
                            model=prepared.llm_provider.model_name,
                        )
                    )
                    persisted = True
                except Exception:
                    logger.warning(
                        "rag_stream_abort_persist_failed",
                        query_id=str(prepared.query_id),
                    )
