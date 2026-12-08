"""Unit tests for Pydantic v2 contract models."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.collections import Collection, CollectionCreateRequest
from app.models.common import DocumentStatus, Error, ErrorCode
from app.models.documents import DocumentDetail, DocumentStatusResponse, DocumentUploadItem
from app.models.events import DocumentProgressEvent, DocumentStatusChangedEvent, HeartbeatEvent
from app.models.health import (
    DependencyHealth,
    DependencyHealthStatus,
    HealthDependencies,
    HealthResponse,
    OverallHealthStatus,
)
from app.models.query import QueryRequest, SourceCitation


def test_document_status_enum_values() -> None:
    assert [s.value for s in DocumentStatus] == [
        "queued",
        "parsing",
        "chunking",
        "embedding",
        "indexing",
        "ready",
        "failed",
    ]


def test_collection_create_request_slug_validation() -> None:
    req = CollectionCreateRequest(collection_id="legal_2026", name="Legal 2026")
    assert req.collection_id == "legal_2026"

    with pytest.raises(ValidationError):
        CollectionCreateRequest(collection_id="INVALID SLUG!", name="Bad")


def test_collection_and_document_models_serialize() -> None:
    now = datetime.now(UTC)
    doc_id = uuid4()
    col = Collection(
        collection_id="default",
        name="Default",
        description=None,
        document_count=1,
        created_at=now,
    )
    assert col.document_count == 1

    item = DocumentUploadItem(
        document_id=doc_id,
        filename="contract.pdf",
        collection_id="default",
        status=DocumentStatus.queued,
        deduplicated=False,
    )
    assert item.deduplicated is False

    detail = DocumentDetail(
        document_id=doc_id,
        collection_id="default",
        filename="contract.pdf",
        content_type="application/pdf",
        file_size_bytes=1024,
        sha256="a" * 64,
        status=DocumentStatus.ready,
        page_count=5,
        chunk_count=12,
        created_at=now,
        updated_at=now,
        completed_at=now,
        error=None,
    )
    assert detail.sha256 == "a" * 64

    status = DocumentStatusResponse(
        document_id=doc_id,
        status=DocumentStatus.failed,
        progress=None,
        updated_at=now,
        error=Error(code=ErrorCode.PARSER_FAILED, message="Corrupt file"),
    )
    assert status.error is not None and status.error.code == ErrorCode.PARSER_FAILED


def test_event_query_and_health_models() -> None:
    now = datetime.now(UTC)
    doc_id = uuid4()

    ev1 = DocumentStatusChangedEvent(
        event_id="1-0",
        timestamp=now,
        document_id=doc_id,
        collection_id="default",
        previous_status=None,
        status=DocumentStatus.queued,
    )
    assert ev1.event == "document.status_changed"

    ev2 = DocumentProgressEvent(
        event_id="2-0",
        timestamp=now,
        document_id=doc_id,
        collection_id="default",
        stage=DocumentStatus.parsing,
        processed_units=5,
        total_units=10,
        percent=50.0,
    )
    assert ev2.percent == 50.0

    hb = HeartbeatEvent(timestamp=now, server_time_ms=1765206630000)
    assert hb.event == "heartbeat"

    q = QueryRequest(query="What is the SLA?", top_k=6)
    assert q.collection_id == "default" and q.stream is True

    with pytest.raises(ValidationError):
        QueryRequest(query="", top_k=6)

    with pytest.raises(ValidationError):
        QueryRequest(query="ok", top_k=99)

    cite = SourceCitation(
        document_id=doc_id,
        filename="sla.pdf",
        page_number=2,
        section="Section 2",
        excerpt="99.9% uptime",
        score=0.95,
        chunk_index=3,
    )
    assert cite.score == 0.95

    dep_ok = DependencyHealth(status=DependencyHealthStatus.ok, latency_ms=1.5)
    dep_off = DependencyHealth(status=DependencyHealthStatus.disabled)
    health = HealthResponse(
        status=OverallHealthStatus.degraded,
        version="1.0.0",
        timestamp=now,
        dependencies=HealthDependencies(
            postgres=dep_ok,
            redis=dep_ok,
            s3=dep_ok,
            qdrant=dep_off,
            llm=dep_off,
            embeddings=dep_off,
            reranker=dep_off,
        ),
    )
    assert health.status == OverallHealthStatus.degraded
