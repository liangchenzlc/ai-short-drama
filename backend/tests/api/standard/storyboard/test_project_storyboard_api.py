import asyncio

import httpx
from fastapi import FastAPI

from short_drama.api.v1.creation.storyboard.management.storyboard import (
    get_storyboard_service,
    router,
)


def test_static_order_route_and_closed_storyboard_inputs():
    calls = []

    class Service:
        def reorder(self, project_id, workspace_id, episode_id, payload):
            calls.append((project_id, workspace_id, episode_id, payload.model_dump()))
            return {"shots_version": 2**60 + 1, "ordered_ids": [2**60]}

    async def run():
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_storyboard_service] = Service
        url = "/api/v1/projects/2/workspaces/3/episodes/4/shots/order"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            response = await client.put(url, json={"shots_version": "1", "shot_ids": ["7"]})
            assert response.status_code == 200
            assert response.json() == {
                "shots_version": str(2**60 + 1),
                "ordered_ids": [str(2**60)],
            }
            assert (
                await client.put(
                    url,
                    json={"shots_version": "1", "shot_ids": ["7", "7"]},
                )
            ).status_code == 422
            assert (
                await client.put(
                    url,
                    json={"shots_version": "1", "shot_ids": ["7"], "position": 1},
                )
            ).status_code == 422
            assert (
                await client.put(
                    "/api/v1/projects/2/shots/order",
                    json={"storyboard_version": "1", "shot_ids": ["7"]},
                )
            ).status_code == 404
        assert calls == [(2, 3, 4, {"shots_version": 1, "shot_ids": [7]})]

    asyncio.run(run())


def test_create_rejects_retired_settings_and_oversize_utf8_script():
    class Service:
        def create(self, *_args, **_kwargs):
            raise AssertionError("invalid request must not reach service")

    async def run():
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_storyboard_service] = Service
        url = "/api/v1/projects/2/workspaces/3/episodes/4/shots"
        headers = {"Idempotency-Key": "closed-input"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            partial = await client.post(
                url,
                headers=headers,
                json={"shots_version": "1", "image_settings": {"resolution": "2K"}},
            )
            assert partial.status_code == 422
            oversized = await client.post(
                url,
                headers=headers,
                json={"shots_version": "1", "script": "汉" * 349526},
            )
            assert oversized.status_code == 422
            source_excerpt = await client.post(
                url,
                headers=headers,
                json={"shots_version": "1", "source_excerpt": "client-owned"},
            )
            assert source_excerpt.status_code == 422
            invalid_duration = await client.post(
                url,
                headers=headers,
                json={"shots_version": "1", "duration_ms": 999},
            )
            assert invalid_duration.status_code == 422

    asyncio.run(run())


def test_delete_requires_both_query_versions_and_has_no_body():
    calls = []

    class Service:
        def delete(
            self, project_id, workspace_id, episode_id, shot_id, *, row_version, shots_version
        ):
            calls.append(
                (project_id, workspace_id, episode_id, shot_id, row_version, shots_version)
            )

    async def run():
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_storyboard_service] = Service
        url = f"/api/v1/projects/2/workspaces/3/episodes/4/shots/{2**60}"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            for query in (
                {},
                {"row_version": "1"},
                {"row_version": "true", "shots_version": "2"},
            ):
                response = await client.delete(url, params=query)
                assert response.status_code == 422
            response = await client.delete(
                url, params={"row_version": "1", "shots_version": str(2**60 + 1)}
            )
            assert response.status_code == 204
            assert response.content == b""
        assert calls == [(2, 3, 4, 2**60, 1, 2**60 + 1)]

    asyncio.run(run())
