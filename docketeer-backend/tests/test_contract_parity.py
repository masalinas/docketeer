"""OpenAPI 3.1 contract parity test comparing FastAPI output against contracts/openapi.yaml."""

from __future__ import annotations

import yaml

from app.core.contract import resolve_contract_path
from app.main import app

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}

CORE_SCHEMAS = {
    "Error",
    "ErrorCode",
    "DocumentStatus",
    "Collection",
    "CollectionCreateRequest",
    "CollectionListResponse",
    "ChatCreateRequest",
    "ChatRenameRequest",
    "ChatSummary",
    "ChatListResponse",
    "ChatMessage",
    "ChatDetail",
    "DocumentUploadItem",
    "DocumentUploadResponse",
    "DocumentListItem",
    "DocumentListResponse",
    "DocumentDetail",
    "DocumentStatusResponse",
    "DocumentStatusChangedEvent",
    "DocumentProgressEvent",
    "HeartbeatEvent",
    "QueryHistoryMessage",
    "QueryRequest",
    "SourceCitation",
    "QueryUsage",
    "QueryResponse",
    "QuerySourcesEvent",
    "QueryTokenEvent",
    "QueryDoneEvent",
    "QueryErrorEvent",
    "OverallHealthStatus",
    "DependencyHealthStatus",
    "DependencyHealth",
    "HealthResponse",
}


def test_openapi_contract_parity() -> None:
    contract_path = resolve_contract_path()
    with contract_path.open("r", encoding="utf-8") as fh:
        contract = yaml.safe_load(fh)

    generated = app.openapi()
    assert generated["openapi"].startswith("3.1.")

    contract_paths = contract["paths"]
    generated_paths = generated["paths"]

    # 1. Exact path parity
    assert set(generated_paths.keys()) == set(contract_paths.keys())

    # 2. Method, operationId, tags, and status-code parity for every operation
    for path, contract_methods in contract_paths.items():
        gen_methods = generated_paths[path]
        expected_verbs = {k for k in contract_methods if k in HTTP_METHODS}
        actual_verbs = {k for k in gen_methods if k in HTTP_METHODS}
        assert actual_verbs == expected_verbs, f"Method mismatch on {path}"

        for verb in expected_verbs:
            c_op = contract_methods[verb]
            g_op = gen_methods[verb]
            assert g_op["operationId"] == c_op["operationId"], (
                f"operationId mismatch on {verb.upper()} {path}"
            )
            assert g_op["tags"] == c_op["tags"], f"tags mismatch on {verb.upper()} {path}"

            c_codes = set(c_op["responses"].keys())
            g_codes = set(g_op["responses"].keys())
            missing_codes = c_codes - g_codes
            assert not missing_codes, (
                f"Missing status codes on {verb.upper()} {path}: {missing_codes}"
            )

    # 3. Core component schema parity
    generated_schemas = set(generated.get("components", {}).get("schemas", {}).keys())
    contract_schemas = set(contract.get("components", {}).get("schemas", {}).keys())
    assert CORE_SCHEMAS.issubset(contract_schemas)
    missing_schemas = CORE_SCHEMAS - generated_schemas
    assert not missing_schemas, f"Missing schemas in FastAPI OpenAPI: {missing_schemas}"
