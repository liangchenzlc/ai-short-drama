import asyncio

import httpx
from sqlalchemy.orm import Session

from short_drama.core.config import Settings
from short_drama.main import create_app


def send(method, path, **kwargs):
    async def run():
        app = create_app(Settings(_env_file=None, auth_enabled=False))
        app.state.session_factory = Session
        app.state.storage = None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://testserver"
        ) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(run())


def test_create_validation_never_echoes_sensitive_input():
    response = send(
        "POST",
        "/api/v1/ai-model-configs/configure",
        headers={"Idempotency-Key": "schema-fixture"},
        json={
            "connection": {
                "preset_key": "custom",
                "display_name": "Fixture",
                "base_url": "https://model.example/v1",
                "apikey": {"accidental_secret": "sensitive-example-credential"},
            },
            "models": [
                {
                    "service_type": "invalid",
                    "name": "Model",
                    "model_key": "m",
                    "interface_type": "auto",
                }
            ],
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert "sensitive-example-credential" not in response.text
    assert "input" not in response.text
    fields = {item["field"] for item in response.json()["error"]["fields"]}
    assert {"models.0.service_type", "connection.apikey"} <= fields


def test_invalid_identifier_and_missing_version_are_422():
    for method, path, body in [
        ("GET", "/api/v1/ai-model-configs/18446744073709551616", None),
        ("GET", "/api/v1/ai-model-configs/1.5", None),
        ("DELETE", "/api/v1/ai-model-configs/1", None),
        ("PATCH", "/api/v1/ai-model-configs/1", {"name": "changed"}),
        ("PUT", "/api/v1/ai-model-configs/1/default", {}),
        ("GET", "/api/v1/ai-model-configs?limit=101", None),
    ]:
        assert send(method, path, json=body).status_code == 422


def test_ai_openapi_exposes_complete_crud_and_default_operation():
    schema = send("GET", "/openapi.json").json()
    paths = schema["paths"]
    assert "get" in paths["/api/v1/ai-model-configs"]
    assert "post" not in paths["/api/v1/ai-model-configs"]
    assert "post" in paths["/api/v1/ai-model-configs/configure"]
    assert {"get", "patch", "delete"} <= paths["/api/v1/ai-model-configs/{config_id}"].keys()
    assert "put" in paths["/api/v1/ai-model-configs/{config_id}/default"]


def test_legacy_writes_are_rejected_and_oversized_upload_stops_at_http_boundary():
    root = "/api/v1/ai-model-configs"
    assert send("POST", root, json={}).status_code == 405
    changed = send(
        "PATCH", root + "/1", json={"row_version": "1", "enabled": 1, "apikey": "fixture"}
    )
    assert changed.status_code == 422 and "fixture" not in changed.text
    response = send(
        "POST", root + "/bundles/preview", files={"file": ("huge.json", b" " * (8 * 1024 * 1024))}
    )
    assert (
        response.status_code == 413 and response.json()["error"]["code"] == "model_bundle_too_large"
    )
