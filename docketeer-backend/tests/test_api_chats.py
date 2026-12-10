"""API tests for /api/v1/chats CRUD, validation, and 404 handling."""

from __future__ import annotations

from uuid import uuid4

from tests.conftest import TestAppBundle


async def test_chats_crud_lifecycle_and_collection_scoping(app_bundle: TestAppBundle) -> None:
    # Create a second collection to test scoping
    col_resp = await app_bundle.client.post(
        "/api/v1/collections",
        json={"collection_id": "legal", "name": "Legal"},
    )
    assert col_resp.status_code == 201

    # Create two chats in default and one in legal
    c1_resp = await app_bundle.client.post(
        "/api/v1/chats",
        json={"collection_id": "default"},
    )
    assert c1_resp.status_code == 201
    c1 = c1_resp.json()
    assert c1["title"] == "New chat"
    assert c1["collection_id"] == "default"
    assert c1["message_count"] == 0

    c2_resp = await app_bundle.client.post(
        "/api/v1/chats",
        json={"collection_id": "default", "title": "  MSA Review  "},
    )
    assert c2_resp.status_code == 201
    c2 = c2_resp.json()
    assert c2["title"] == "MSA Review"

    legal_chat_resp = await app_bundle.client.post(
        "/api/v1/chats",
        json={"collection_id": "legal", "title": "NDA Questions"},
    )
    assert legal_chat_resp.status_code == 201

    # List default chats excludes legal
    list_resp = await app_bundle.client.get("/api/v1/chats", params={"collection_id": "default"})
    assert list_resp.status_code == 200
    items = list_resp.json()["items"]
    assert {item["chat_id"] for item in items} == {c1["chat_id"], c2["chat_id"]}

    # Retrieve detail
    detail_resp = await app_bundle.client.get(f"/api/v1/chats/{c1['chat_id']}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["chat_id"] == c1["chat_id"]
    assert detail["messages"] == []

    # Rename chat
    rename_resp = await app_bundle.client.patch(
        f"/api/v1/chats/{c1['chat_id']}",
        json={"title": "  Updated Architecture Chat  "},
    )
    assert rename_resp.status_code == 200
    assert rename_resp.json()["title"] == "Updated Architecture Chat"

    # Delete chat
    del_resp = await app_bundle.client.delete(f"/api/v1/chats/{c1['chat_id']}")
    assert del_resp.status_code == 204

    # Subsequent GET returns 404 CHAT_NOT_FOUND
    missing_resp = await app_bundle.client.get(f"/api/v1/chats/{c1['chat_id']}")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "CHAT_NOT_FOUND"


async def test_chats_error_cases_and_validation(app_bundle: TestAppBundle) -> None:
    # Unknown collection -> 404 COLLECTION_NOT_FOUND
    list_missing = await app_bundle.client.get(
        "/api/v1/chats", params={"collection_id": "no-such-col"}
    )
    assert list_missing.status_code == 404
    assert list_missing.json()["code"] == "COLLECTION_NOT_FOUND"

    create_missing = await app_bundle.client.post(
        "/api/v1/chats", json={"collection_id": "no-such-col"}
    )
    assert create_missing.status_code == 404
    assert create_missing.json()["code"] == "COLLECTION_NOT_FOUND"

    # Unknown chat UUID -> 404 CHAT_NOT_FOUND on GET, PATCH, DELETE
    unknown_id = str(uuid4())
    for method, kwargs in [
        ("get", {}),
        ("patch", {"json": {"title": "New Title"}}),
        ("delete", {}),
    ]:
        resp = await getattr(app_bundle.client, method)(f"/api/v1/chats/{unknown_id}", **kwargs)
        assert resp.status_code == 404
        assert resp.json()["code"] == "CHAT_NOT_FOUND"

    # Validation errors on rename (whitespace-only and >200 chars)
    created = (
        await app_bundle.client.post("/api/v1/chats", json={"collection_id": "default"})
    ).json()
    blank = await app_bundle.client.patch(
        f"/api/v1/chats/{created['chat_id']}", json={"title": "   "}
    )
    assert blank.status_code == 422
    assert blank.json()["code"] == "VALIDATION_ERROR"

    oversized = await app_bundle.client.patch(
        f"/api/v1/chats/{created['chat_id']}", json={"title": "x" * 201}
    )
    assert oversized.status_code == 422
    assert oversized.json()["code"] == "VALIDATION_ERROR"
