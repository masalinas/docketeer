"""API tests for document upload, deduplication, pagination, status polling, and deletion."""

from __future__ import annotations

from uuid import UUID, uuid4

from app.core import constants
from app.db.repositories import DocumentRepository
from app.models.common import DocumentStatus
from tests.conftest import TestAppBundle


def _minimal_pdf(body_marker: bytes = b"sample") -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"% " + body_marker + b"\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000058 00000 n \n0000000115 00000 n \n"
        b"trailer << /Size 4 /Root 1 0 R >>\nstartxref\n190\n%%EOF\n"
    )


async def test_upload_deduplicate_list_status_and_delete(app_bundle: TestAppBundle) -> None:
    pdf_bytes = _minimal_pdf(b"contract-v1")
    md_bytes = b"# Architecture\nPrivate RAG."

    # 1. Batch upload 2 files -> 202 Accepted
    resp = await app_bundle.client.post(
        "/api/v1/documents",
        files=[
            ("files", ("msa.pdf", pdf_bytes, "application/pdf")),
            ("files", ("notes.md", md_bytes, "text/markdown")),
        ],
        data={"collection_id": "default"},
    )
    assert resp.status_code == 202
    items = resp.json()["items"]
    assert len(items) == 2
    assert all(i["status"] == "queued" and i["deduplicated"] is False for i in items)

    doc_id = items[0]["document_id"]
    # Verify S3 persistence and stream:parse enqueue
    assert len(app_bundle.blob_store.objects) == 2
    stream_entries = await app_bundle.redis.xrange(constants.STREAM_PARSE, min="-", max="+")
    assert len(stream_entries) == 2

    # 2. Re-uploading identical PDF in same collection -> deduplicated=True, no new stream entry
    dup_resp = await app_bundle.client.post(
        "/api/v1/documents",
        files=[("files", ("msa-copy.pdf", pdf_bytes, "application/pdf"))],
        data={"collection_id": "default"},
    )
    assert dup_resp.status_code == 202
    dup_item = dup_resp.json()["items"][0]
    assert dup_item["document_id"] == doc_id
    assert dup_item["deduplicated"] is True
    assert len(await app_bundle.redis.xrange(constants.STREAM_PARSE, min="-", max="+")) == 2

    # 3. GET /documents/{id} detail
    detail_resp = await app_bundle.client.get(f"/api/v1/documents/{doc_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["filename"] == "msa.pdf"
    assert len(detail["sha256"]) == 64
    assert detail["error"] is None

    # 4. GET /documents/{id}/status includes Retry-After for queued, omits for terminal ready
    status_resp = await app_bundle.client.get(f"/api/v1/documents/{doc_id}/status")
    assert status_resp.status_code == 200
    assert status_resp.headers.get("retry-after") == "2"
    assert status_resp.json()["status"] == "queued"

    async with app_bundle.session_factory() as session:
        row = await DocumentRepository(session).get_by_id(UUID(doc_id))
        assert row is not None
        row.status = DocumentStatus.ready.value
        await session.commit()

    ready_status_resp = await app_bundle.client.get(f"/api/v1/documents/{doc_id}/status")
    assert ready_status_resp.status_code == 200
    assert "retry-after" not in ready_status_resp.headers
    assert ready_status_resp.json()["status"] == "ready"

    # 5. Pagination and filtering
    list_p1 = await app_bundle.client.get("/api/v1/documents?limit=1")
    assert list_p1.status_code == 200
    assert len(list_p1.json()["items"]) == 1
    assert list_p1.json()["has_more"] is True
    next_cursor = list_p1.json()["next_cursor"]

    list_p2 = await app_bundle.client.get(f"/api/v1/documents?limit=1&cursor={next_cursor}")
    assert list_p2.status_code == 200
    assert len(list_p2.json()["items"]) == 1
    assert list_p2.json()["has_more"] is False

    bad_cursor = await app_bundle.client.get("/api/v1/documents?cursor=corrupt!!!")
    assert bad_cursor.status_code == 400
    assert bad_cursor.json()["code"] == "INVALID_CURSOR"

    # 6. DELETE cleans raw/ + parsed/ in S3, calls vector cleanup, deletes DB row
    app_bundle.blob_store.objects[f"parsed/{doc_id}/doc.json"] = (b"{}", "application/json")
    del_resp = await app_bundle.client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 204
    assert UUID(doc_id) in app_bundle.vector_cleanup.deleted_ids
    assert not any(doc_id in k for k in app_bundle.blob_store.objects)

    missing_resp = await app_bundle.client.get(f"/api/v1/documents/{doc_id}")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "DOCUMENT_NOT_FOUND"


async def test_upload_error_cases_and_s3_outage(app_bundle: TestAppBundle) -> None:
    # Unknown collection -> 404
    nf = await app_bundle.client.post(
        "/api/v1/documents",
        files=[("files", ("a.txt", b"hello", "text/plain"))],
        data={"collection_id": "nonexistent"},
    )
    assert nf.status_code == 404
    assert nf.json()["code"] == "COLLECTION_NOT_FOUND"

    # Spoofed PDF -> 415
    bad_type = await app_bundle.client.post(
        "/api/v1/documents",
        files=[("files", ("fake.pdf", b"plain text", "application/pdf"))],
    )
    assert bad_type.status_code == 415
    assert bad_type.json()["code"] == "INVALID_FILE_TYPE"

    # Empty file -> 400
    empty = await app_bundle.client.post(
        "/api/v1/documents",
        files=[("files", ("empty.txt", b"", "text/plain"))],
    )
    assert empty.status_code == 400
    assert empty.json()["code"] == "EMPTY_FILE"

    # S3 unavailable -> 503 with zero orphaned DB rows or queue jobs
    app_bundle.blob_store.fail_uploads = True
    outage = await app_bundle.client.post(
        "/api/v1/documents",
        files=[("files", ("ok.txt", b"hello", "text/plain"))],
    )
    assert outage.status_code == 503
    assert len(await app_bundle.redis.xrange(constants.STREAM_PARSE, min="-", max="+")) == 0
    docs_after = await app_bundle.client.get("/api/v1/documents")
    assert docs_after.json()["items"] == []

    # Delete unknown document -> 404
    del_missing = await app_bundle.client.delete(f"/api/v1/documents/{uuid4()}")
    assert del_missing.status_code == 404
    assert del_missing.json()["code"] == "DOCUMENT_NOT_FOUND"


async def test_concurrent_duplicate_upload_race_recovery(app_bundle: TestAppBundle) -> None:
    import asyncio

    pdf_bytes = _minimal_pdf(b"race-condition-payload")
    resp1, resp2 = await asyncio.gather(
        app_bundle.client.post(
            "/api/v1/documents",
            files=[("files", ("race.pdf", pdf_bytes, "application/pdf"))],
        ),
        app_bundle.client.post(
            "/api/v1/documents",
            files=[("files", ("race.pdf", pdf_bytes, "application/pdf"))],
        ),
    )
    assert resp1.status_code == 202
    assert resp2.status_code == 202
    item1 = resp1.json()["items"][0]
    item2 = resp2.json()["items"][0]
    assert item1["document_id"] == item2["document_id"]
    assert {item1["deduplicated"], item2["deduplicated"]} == {False, True}
    # Exactly one blob remains in S3 (no leaked duplicate) and one parse job was enqueued
    assert len(app_bundle.blob_store.objects) == 1
    assert len(await app_bundle.redis.xrange(constants.STREAM_PARSE, min="-", max="+")) == 1
