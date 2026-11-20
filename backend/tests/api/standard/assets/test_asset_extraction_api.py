import asyncio

import httpx
from fastapi import FastAPI

from short_drama.api.v1.creation.storyboard.management.generation import router


def test_retired_extraction_routes_are_unregistered():
    async def run():
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        root = "/api/v1/projects/1/asset-extraction-results/99999999999999999"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            for method, url in (("GET", root), ("PATCH", root), ("POST", root + "/apply")):
                assert (await client.request(method, url)).status_code == 404

    asyncio.run(run())
