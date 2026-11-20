"""The original list route parses and forwards stable scope identifiers."""

import asyncio

import httpx
from fastapi import FastAPI

from short_drama.api.dependencies.generations import get_ai_generation_service
from short_drama.api.v1.generations.admission.router import router
from tests.api.shared.model_config.test_ai_validation import send


def test_generation_history_exposes_stable_scope_identifier_contract():
    document = send("GET", "/openapi.json").json()
    parameters = document["paths"]["/api/v1/ai/generations"]["get"]["parameters"]
    names = {item["name"] for item in parameters}
    assert {"workspace_id", "episode_id"} <= names
    assert "episode_number" not in names
    for name in ("workspace_id", "episode_id"):
        for invalid in ("0", "1.5", "18446744073709551616"):
            assert send("GET", f"/api/v1/ai/generations?{name}={invalid}").status_code == 422


def test_generation_history_forwards_exact_large_scope_ids_and_pagination():
    class QueryBoundary:
        def list(self, offset, limit, filters):
            return {"offset": offset, "limit": limit, "filters": filters}

    async def request():
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_ai_generation_service] = QueryBoundary
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            return await client.get(
                "/ai/generations",
                params={
                    "workspace_id": "90071992547409931",
                    "episode_id": "90071992547409932",
                    "source_scene": "script_rewrite",
                    "source_id": "90071992547409932",
                    "offset": 1,
                    "limit": 2,
                },
            )

    response = asyncio.run(request())
    assert response.status_code == 200
    result = response.json()
    assert result["offset"] == 1 and result["limit"] == 2
    assert result["filters"]["workspace_id"] == 90071992547409931
    assert result["filters"]["episode_id"] == result["filters"]["source_id"] == 90071992547409932
