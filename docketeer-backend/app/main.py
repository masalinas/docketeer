"""FastAPI application factory, lifespan wiring, and unified error handlers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.adapters.provider_factory import (
    build_embedding_provider,
    build_llm_provider,
    build_reranker_provider,
    close_if_closable,
)
from app.adapters.qdrant_cleanup import QdrantVectorCleaner
from app.adapters.qdrant_store import QdrantVectorStore
from app.adapters.redis_event_bus import RedisEventBus
from app.adapters.redis_queue import RedisStreamQueue
from app.adapters.s3_blob_store import S3BlobStore
from app.adapters.sparse_bm25 import FastEmbedSparseEncoder
from app.api.ops import ops_router
from app.api.v1.router import api_v1_router
from app.core.config import Settings
from app.core.config import settings as default_settings
from app.core.exceptions import DocketeerError
from app.core.logging import configure_logging, logger
from app.core.middleware import RequestObservabilityMiddleware
from app.core.rate_limit import RateLimitMiddleware
from app.db.repositories import CollectionRepository
from app.db.session import create_engine_and_sessionmaker
from app.models.common import Error, ErrorCode
from app.ports.blob_store import BlobStore
from app.ports.embeddings import EmbeddingProvider, SparseEncoder
from app.ports.event_bus import EventBus
from app.ports.llm import LLMProvider
from app.ports.queue import QueueBackend
from app.ports.reranker import RerankerProvider
from app.ports.vector_cleanup import VectorCleanupPort
from app.ports.vector_store import VectorStore
from app.services.health import HealthService
from app.services.ingestion import IngestionService
from app.services.rag_query import RagQueryService


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DocketeerError)
    async def handle_docketeer_error(_: Request, exc: DocketeerError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_error_model().model_dump(mode="json"),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        err = Error(
            code=ErrorCode.VALIDATION_ERROR,
            message="Request validation failed for one or more fields.",
            details={"errors": jsonable_encoder(exc.errors())},
        )
        return JSONResponse(status_code=422, content=err.model_dump(mode="json"))

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = ErrorCode.INTERNAL_ERROR
        if exc.status_code == 404:
            code = ErrorCode.DOCUMENT_NOT_FOUND
        elif exc.status_code in {400, 422}:
            code = ErrorCode.VALIDATION_ERROR
        elif exc.status_code == 413:
            code = ErrorCode.FILE_TOO_LARGE
        elif exc.status_code == 415:
            code = ErrorCode.INVALID_FILE_TYPE
        elif exc.status_code == 429:
            code = ErrorCode.RATE_LIMITED
        err = Error(code=code, message=str(exc.detail))
        return JSONResponse(status_code=exc.status_code, content=err.model_dump(mode="json"))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_exception", error=str(exc))
        err = Error(
            code=ErrorCode.INTERNAL_ERROR,
            message="An unexpected internal error occurred.",
        )
        return JSONResponse(status_code=500, content=err.model_dump(mode="json"))


def create_app(
    *,
    app_settings: Settings | None = None,
    engine: AsyncEngine | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    blob_store: BlobStore | None = None,
    queue: QueueBackend | None = None,
    event_bus: EventBus | None = None,
    vector_cleanup: VectorCleanupPort | None = None,
    vector_store: VectorStore | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    sparse_encoder: SparseEncoder | None = None,
    reranker: RerankerProvider | None = None,
    llm_provider: LLMProvider | None = None,
    redis_client: Redis | None = None,
) -> FastAPI:
    """Create and wire the FastAPI application (supports dependency injection for tests)."""
    cfg = app_settings or default_settings
    configure_logging(cfg.log_level, cfg.debug)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        owns_engine = engine is None
        owns_redis = redis_client is None and (queue is None or event_bus is None)
        owns_qdrant = vector_cleanup is None
        owns_vector_store = vector_store is None and bool(cfg.qdrant_url)
        owns_embedder = embedding_provider is None
        owns_llm = llm_provider is None
        owns_reranker = reranker is None

        db_engine: AsyncEngine
        db_sessions: async_sessionmaker[AsyncSession]
        if engine is not None and session_factory is not None:
            db_engine = engine
            db_sessions = session_factory
        else:
            db_engine, db_sessions = create_engine_and_sessionmaker(
                cfg.database_url,
                pool_size=cfg.db_pool_size,
                max_overflow=cfg.db_max_overflow,
                echo=cfg.debug,
            )

        r_client: Redis | None = redis_client
        if r_client is None and (queue is None or event_bus is None):
            r_client = Redis.from_url(cfg.redis_url, decode_responses=False)

        s3_adapter: BlobStore = blob_store or S3BlobStore(
            bucket=cfg.s3_bucket,
            endpoint_url=cfg.s3_endpoint_url,
            access_key=cfg.s3_access_key,
            secret_key=cfg.s3_secret_key,
            region=cfg.s3_region,
        )
        queue_adapter: QueueBackend
        if queue is not None:
            queue_adapter = queue
        else:
            assert r_client is not None
            queue_adapter = RedisStreamQueue(r_client)

        bus_adapter: EventBus
        if event_bus is not None:
            bus_adapter = event_bus
        else:
            assert r_client is not None
            bus_adapter = RedisEventBus(r_client, history_maxlen=cfg.sse_history_maxlen)

        qdrant_adapter: VectorCleanupPort
        qdrant_concrete: QdrantVectorCleaner | None = None
        if vector_cleanup is not None:
            qdrant_adapter = vector_cleanup
        else:
            qdrant_concrete = QdrantVectorCleaner(
                qdrant_url=cfg.qdrant_url,
                collection_name=cfg.qdrant_collection,
                api_key=cfg.qdrant_api_key,
            )
            qdrant_adapter = qdrant_concrete

        embed_adapter: EmbeddingProvider | None = (
            embedding_provider if embedding_provider is not None else build_embedding_provider(cfg)
        )

        vs_adapter: VectorStore | None = None
        vs_concrete: QdrantVectorStore | None = None
        if vector_store is not None:
            vs_adapter = vector_store
        elif cfg.qdrant_url:
            vs_concrete = QdrantVectorStore(
                qdrant_url=cfg.qdrant_url,
                model_name=cfg.embedding_model,
                dimension=cfg.embedding_dimension,
                alias_name=cfg.qdrant_collection,
                api_key=cfg.qdrant_api_key,
                prefer_grpc=cfg.qdrant_prefer_grpc,
                quantization_enabled=cfg.qdrant_quantization_enabled,
                upsert_batch_size=cfg.qdrant_upsert_batch_size,
                auto_switch_alias=cfg.qdrant_auto_switch_alias,
            )
            vs_adapter = vs_concrete

        sparse_adapter: SparseEncoder = sparse_encoder or FastEmbedSparseEncoder(
            mode=cfg.sparse_encoder,
            fallback_to_hash=False,
        )

        reranker_adapter: RerankerProvider = (
            reranker if reranker is not None else build_reranker_provider(cfg)
        )

        llm_adapter: LLMProvider | None = (
            llm_provider if llm_provider is not None else build_llm_provider(cfg)
        )

        # Best-effort startup initialization (does not crash health endpoint if a store starts slowly)
        try:
            await s3_adapter.ensure_bucket()
        except Exception as exc:
            logger.warning("startup_s3_bucket_init_failed", error=str(exc))

        try:
            async with db_sessions() as init_session:
                await CollectionRepository(init_session).ensure_default()
        except Exception as exc:
            logger.warning("startup_default_collection_seed_failed", error=str(exc))

        application.state.settings = cfg
        application.state.engine = db_engine
        application.state.session_factory = db_sessions
        application.state.redis_client = r_client
        application.state.blob_store = s3_adapter
        application.state.queue = queue_adapter
        application.state.event_bus = bus_adapter
        application.state.vector_cleanup = qdrant_adapter
        application.state.vector_store = vs_adapter
        application.state.embedding_provider = embed_adapter
        application.state.sparse_encoder = sparse_adapter
        application.state.reranker = reranker_adapter
        application.state.llm_provider = llm_adapter
        application.state.ingestion_service = IngestionService(
            settings=cfg,
            blob_store=s3_adapter,
            queue=queue_adapter,
            event_bus=bus_adapter,
            vector_cleanup=qdrant_adapter,
        )
        application.state.rag_query_service = RagQueryService(
            settings=cfg,
            vector_store=vs_adapter,
            embedding_provider=embed_adapter,
            sparse_encoder=sparse_adapter,
            reranker=reranker_adapter,
            llm_provider=llm_adapter,
            session_factory=db_sessions,
        )
        application.state.health_service = HealthService(
            settings=cfg,
            engine=db_engine,
            blob_store=s3_adapter,
            queue=queue_adapter,
            vector_cleanup=qdrant_adapter,
            embedding_provider=embed_adapter,
            llm_provider=llm_adapter,
            reranker=reranker_adapter,
        )

        logger.info("docketeer_api_started", version=cfg.app_version)
        try:
            yield
        finally:
            if owns_llm:
                await close_if_closable(llm_adapter)
            if owns_reranker:
                await close_if_closable(reranker_adapter)
            if owns_vector_store and vs_concrete is not None:
                await vs_concrete.close()
            if owns_embedder:
                await close_if_closable(embed_adapter)
            if owns_qdrant and qdrant_concrete is not None:
                await qdrant_concrete.close()
            if owns_redis and r_client is not None:
                await r_client.aclose()
            if owns_engine:
                await db_engine.dispose()
            logger.info("docketeer_api_stopped")

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        lifespan=lifespan,
        openapi_tags=[
            {"name": "collections", "description": "Document collection management."},
            {"name": "chats", "description": "Persistent RAG chat sessions and message histories."},
            {"name": "documents", "description": "Asynchronous document ingestion and lifecycle."},
            {"name": "events", "description": "Real-time pipeline SSE event streaming."},
            {"name": "query", "description": "RAG query and citation retrieval."},
            {"name": "system", "description": "System liveness and dependency diagnostics."},
        ],
    )
    _register_exception_handlers(application)
    application.include_router(ops_router)
    application.include_router(api_v1_router)

    if cfg.rate_limit_enabled:
        application.add_middleware(
            RateLimitMiddleware,
            window_seconds=cfg.rate_limit_window_seconds,
            upload_limit=cfg.rate_limit_upload_per_minute,
            query_limit=cfg.rate_limit_query_per_minute,
            trust_proxy_headers=cfg.trust_proxy_headers,
            fail_open=cfg.rate_limit_fail_open,
        )

    if cfg.cors_origins_list:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Last-Event-ID"],
            expose_headers=[
                "X-Request-ID",
                "Retry-After",
                "X-RateLimit-Limit",
                "X-RateLimit-Remaining",
                "X-RateLimit-Reset",
            ],
        )

    application.add_middleware(
        RequestObservabilityMiddleware,
        security_headers_enabled=cfg.security_headers_enabled,
    )

    # Ensure SSE union schemas are registered in generated OpenAPI components for parity checks
    original_openapi = application.openapi

    def custom_openapi() -> dict[str, Any]:
        if application.openapi_schema:
            return application.openapi_schema
        schema = original_openapi()
        from app.models.events import (
            DocumentProgressEvent,
            DocumentStatusChangedEvent,
            HeartbeatEvent,
        )
        from app.models.query import (
            QueryDoneEvent,
            QueryErrorEvent,
            QuerySourcesEvent,
            QueryTokenEvent,
        )

        extra_models: list[type[BaseModel]] = [
            DocumentStatusChangedEvent,
            DocumentProgressEvent,
            HeartbeatEvent,
            QuerySourcesEvent,
            QueryTokenEvent,
            QueryDoneEvent,
            QueryErrorEvent,
        ]
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for model in extra_models:
            model_schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
            defs = model_schema.pop("$defs", {})
            for def_name, def_body in defs.items():
                components.setdefault(def_name, def_body)
            components.setdefault(model.__name__, model_schema)
        application.openapi_schema = schema
        return schema

    application.openapi = custom_openapi  # type: ignore[method-assign]
    return application


app = create_app()
