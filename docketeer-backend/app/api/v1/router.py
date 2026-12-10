"""Aggregated API v1 router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import chats, collections, documents, events, health, query
from app.core.constants import API_V1_PREFIX

api_v1_router = APIRouter(prefix=API_V1_PREFIX)
api_v1_router.include_router(collections.router)
api_v1_router.include_router(chats.router)
api_v1_router.include_router(documents.router)
api_v1_router.include_router(events.router)
api_v1_router.include_router(query.router)
api_v1_router.include_router(health.router)
