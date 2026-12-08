"""FastAPI dependency providers backed by application state."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import cast

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.ports.event_bus import EventBus
from app.services.health import HealthService
from app.services.ingestion import IngestionService
from app.services.rag_query import RagQueryService


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def get_ingestion_service(request: Request) -> IngestionService:
    return cast(IngestionService, request.app.state.ingestion_service)


def get_event_bus(request: Request) -> EventBus:
    return cast(EventBus, request.app.state.event_bus)


def get_health_service(request: Request) -> HealthService:
    return cast(HealthService, request.app.state.health_service)


def get_rag_query_service(request: Request) -> RagQueryService:
    return cast(RagQueryService, request.app.state.rag_query_service)
