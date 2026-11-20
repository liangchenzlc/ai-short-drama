import asyncio

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from short_drama.api.dependencies.session import get_session
from short_drama.api.v1.creation.storyboard.management.generation import router
from short_drama.schemas.creation.storyboard.management.storyboard import StoryboardResultPage
from tests.api.standard.writing.test_workspace_documents_api import (
    documents_http as documents_http,
)


def preview_payload():
    return {
        "generation_id": "9007199254740993",
        "items": [
            {
                "position": 21,
                "title": "next shot",
                "shot_size": "close_up",
                "script": "opening",
                "duration_ms": 4500,
                "asset_ids": ["9007199254740995"],
                "source_excerpt": "source",
                "story_beat": "turn",
                "assets": [
                    {
                        "id": "9007199254740995",
                        "kind": "scene",
                        "name": "frozen name",
                        "available": False,
                        "snapshot_missing": False,
                    }
                ],
            }
        ],
        "total": 25,
        "total_duration_ms": 100000,
        "offset": 20,
        "limit": 20,
        "applied": None,
    }


def test_storyboard_preview_http_contract_serializes_large_identifiers_and_complete_fields(
    monkeypatch,
):
    calls = []

    class Service:
        def __init__(self, _session):
            pass

        def storyboard_result_page(self, *args):
            calls.append(args)
            return preview_payload()

    monkeypatch.setattr(
        "short_drama.api.v1.creation.storyboard.management.generation.GenerationBusinessService",
        Service,
    )

    async def run():
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_session] = lambda: None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            path = "/api/v1/projects/2/storyboard-results/9007199254740993/shots"
            response = await client.get(path, params={"offset": 20, "limit": 20})
            assert response.status_code == 200
            assert response.json() == preview_payload()
            assert (await client.get(path, params={"offset": -1})).status_code == 422
            assert (await client.get(path, params={"limit": 101})).status_code == 422
        assert calls == [(2, 9007199254740993, 20, 20)]

    asyncio.run(run())


@pytest.mark.parametrize("duration", [999, 3600001])
def test_storyboard_preview_rejects_out_of_range_candidate_durations(duration):
    payload = preview_payload()
    payload["items"][0]["duration_ms"] = duration
    with pytest.raises(ValidationError):
        StoryboardResultPage.model_validate(payload)


def test_old_adopted_storyboard_receipt_stays_readable_without_guessing_scope(documents_http):
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord
    from tests.support.generation_fixtures import config
    from tests.support.integration.identity import actor
    from tests.support.workbench_fixtures import new_episode
    from tests.unit.shared.generation.test_workspace_sources import storyboard_task

    client, project, factory = documents_http
    with factory() as session:
        session.info["actor"] = actor()
        config(session, "text")
        episode = new_episode(session, project, script="林晚展开信纸。")
        generation_id = storyboard_task(session, project, episode)
        record = session.scalar(select(AIGenerationRecord))
        source = {"scene": "script_shots", "project_id": str(project.id), "episode_number": 1}
        legacy = {
            "mode": "append",
            "shot_ids": ["9007199254740993"],
            "applied_at": "2026-11-10T00:00:00",
            "storyboard_version": "9",
        }
        result = {**record.response_data["business_result"], "applied": legacy}
        record.request_data = {**record.request_data, "source": source}
        record.response_data = {**record.response_data, "business_result": result}
        session.commit()
    path = f"/api/v1/projects/{project.id}/storyboard-results/{generation_id}"
    preview = client.get(path + "/shots")
    assert preview.status_code == 200, preview.text
    applied = preview.json()["applied"]
    assert applied["mode"] == "append" and applied["shot_ids"] == legacy["shot_ids"]
    for field in ("workspace_id", "episode_id", "before_shots_version", "after_shots_version"):
        assert applied[field] is None
    refused = client.post(
        path + "/apply", json={"mode": "append", "row_version": "1", "shots_version": "1"}
    )
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "source_mismatch"
    with factory() as session:
        session.info["actor"] = actor()
        assert (
            session.scalar(select(AIGenerationRecord.response_data))["business_result"]["applied"]
            == legacy
        )


def test_current_storyboard_apply_returns_frozen_scope_and_episode_tokens(documents_http):
    from tests.support.generation_fixtures import config
    from tests.support.integration.identity import actor
    from tests.support.workbench_fixtures import new_episode
    from tests.unit.shared.generation.test_workspace_sources import storyboard_task

    client, project, factory = documents_http
    with factory() as session:
        session.info["actor"] = actor()
        config(session, "text")
        episode = new_episode(session, project, script="林晚展开信纸。")
        generation_id = storyboard_task(session, project, episode)
    path = f"/api/v1/projects/{project.id}/storyboard-results/{generation_id}/apply"
    assert (
        client.post(
            path, json={"mode": "append", "content_version": "1", "storyboard_version": "1"}
        ).status_code
        == 422
    )
    response = client.post(path, json={"mode": "append", "row_version": "1", "shots_version": "1"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["workspace_id"] == str(project.active_workspace_id)
    assert result["episode_id"] == str(episode.id)
    assert result["before_shots_version"] == "1" and result["after_shots_version"] == "2"
    assert not result["already_applied"] and len(result["shot_ids"]) == 1
    assert "applied_at" not in result
