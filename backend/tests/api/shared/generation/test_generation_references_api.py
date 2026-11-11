import asyncio

import httpx

import short_drama.api.v1.generations.references.references as generation_references
from short_drama.api.dependencies.session import get_session
from short_drama.core.config import Settings
from short_drama.main import create_app


def test_retired_entity_reference_routes_are_absent():
    app = create_app(Settings(_env_file=None))
    paths = app.openapi()["paths"]
    assert "/api/v1/generation-references/{kind}/{owner_id}" not in paths
    assert "/api/v1/generation-references/{kind}/{owner_id}/{media_id}" not in paths


def test_standalone_reference_upload_needs_no_owner_or_version(monkeypatch):
    class Uploads:
        def __init__(self, session, settings, storage):
            pass

        def upload(self, stream, size, name, content_type):
            assert (stream.read(), size, name, content_type) == (
                b"image",
                5,
                "reference.png",
                "image/png",
            )
            return {"media_id": str(2**60), "name": name, "url": "https://signed.test/ref.png"}

    monkeypatch.setattr(generation_references, "TaskReferenceService", Uploads)

    async def run():
        app = create_app(Settings(_env_file=None))
        app.state.settings = Settings(_env_file=None)
        app.state.storage = None
        app.dependency_overrides[get_session] = lambda: None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            url = "/api/v1/generation-references/uploads"
            assert (await client.post(url)).status_code == 422
            result = await client.post(
                url, files={"file": ("reference.png", b"image", "image/png")}
            )
            assert result.status_code == 201
            assert result.json()["media_id"] == str(2**60)

    asyncio.run(run())
