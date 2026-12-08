"""API tests for GET and POST /api/v1/collections."""

from __future__ import annotations

from tests.conftest import TestAppBundle


async def test_list_collections_always_includes_default(app_bundle: TestAppBundle) -> None:
    resp = await app_bundle.client.get("/api/v1/collections")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["collection_id"] == "default"
    assert body["items"][0]["document_count"] == 0


async def test_create_collection_and_conflict_and_validation(app_bundle: TestAppBundle) -> None:
    resp = await app_bundle.client.post(
        "/api/v1/collections",
        json={
            "collection_id": "legal",
            "name": "Legal & Compliance",
            "description": "Contracts and NDAs",
        },
    )
    assert resp.status_code == 201
    created = resp.json()
    assert created["collection_id"] == "legal"
    assert created["document_count"] == 0

    # Duplicate returns 409 Conflict with Error envelope
    dup = await app_bundle.client.post(
        "/api/v1/collections",
        json={"collection_id": "legal", "name": "Duplicate"},
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "COLLECTION_ALREADY_EXISTS"

    # Invalid slug returns 422 VALIDATION_ERROR envelope
    bad = await app_bundle.client.post(
        "/api/v1/collections",
        json={"collection_id": "BAD SLUG!", "name": "Invalid"},
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "VALIDATION_ERROR"
