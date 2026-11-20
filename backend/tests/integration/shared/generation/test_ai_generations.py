"""MySQL service transactions and JSON source filtering in an isolated database."""

import pytest
from sqlalchemy import select

from short_drama.core.exceptions import Conflict, WorkflowError
from short_drama.domain import AIGenerationRecord, ShotImage
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from tests.integration.standard.assets.test_asset_image_generation import choose, drain, groups
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.support.workbench_fixtures import new_shot, saved_image_request

pytestmark = pytest.mark.integration


def test_generation_source_history_candidates_and_explicit_adoption(flow):
    shot = new_shot(flow.session, flow.project, flow.episode, script="Original script")
    scope = (flow.project.id, flow.project.active_workspace_id, flow.episode.id)
    board = ProjectStoryboardService(flow.session)
    request = {
        "config_id": str(flow.config.id),
        "input": {"prompt": "Rain"},
        "parameters": {"aspect": "16:9", "resolution": "2K", "count": 4},
        "source": {
            "scene": "shot_image",
            "project_id": str(scope[0]),
            "workspace_id": str(scope[1]),
            "episode_id": str(scope[2]),
            "shot_id": str(shot.id),
            "layout": "single",
            "context_mode": "saved",
            "row_version": str(shot.row_version),
            "context_hash": shot.context_hash,
        },
    }
    service = flow.generations
    created, is_new = service.create(
        "image", saved_image_request(service, request), "mysql-generation"
    )
    assert is_new
    assert (
        service.create("image", saved_image_request(service, request), "mysql-generation")[1]
        is False
    )
    with pytest.raises(Conflict):
        service.create(
            "image",
            saved_image_request(service, request | {"input": {"prompt": "Sun"}}),
            "mysql-generation",
        )
    filters = {
        "project_id": scope[0],
        "workspace_id": scope[1],
        "episode_id": scope[2],
        "source_scene": "shot_image",
        "source_id": shot.id,
    }
    assert service.list(filters=filters)["total"] == 1
    assert service.list(filters=filters | {"source_id": shot.id + 1})["total"] == 0
    with flow.session.begin():
        record = flow.session.scalar(select(AIGenerationRecord))
        frozen = record.request_data
        assert frozen["source_snapshot"]["shot"]["script"] == "Original script"
        assert flow.session.scalar(select(ShotImage)) is None
    assert drain(flow, created["generation_id"]) == "succeeded"
    flow.session.expire_all()
    detail = service.detail(created["generation_id"])
    assert len(detail["result"]["assets"]) == 4
    assert flow.media.list(filters=filters)["total"] == 4
    assert detail["source_snapshot"] == frozen["source_snapshot"]
    group = groups(flow).current("shot", shot.id)
    assert len(group["items"]) == 4 and group["primary_index"] == 1
    target = {
        "target": {"type": "shot_image", "id": str(shot.id)},
        "expected_media_id": None,
        "expected_row_version": str(shot.row_version),
        "expected_context_hash": shot.context_hash,
    }
    with pytest.raises(WorkflowError) as retired:
        flow.media.apply(detail["result"]["assets"][0]["asset_id"], target)
    assert retired.value.code == "image_group_adoption_required"
    selected = choose(flow, group, 2)
    current = board.get(*scope, shot.id)
    assert current.image.media_id == int(selected["items"][1]["media_id"])
    assert current.context_hash == shot.context_hash
    with pytest.raises(WorkflowError) as stale:
        choose(flow, group, 3)
    assert stale.value.code == "image_version_conflict"
    assert board.get(*scope, shot.id) == current
    same = choose(flow, selected, 2)
    assert board.get(*scope, shot.id) == current
    assert same["primary_version"] == str(int(selected["primary_version"]) + 1)
    changed = choose(flow, same, 3)
    assert board.get(*scope, shot.id).image.media_id == int(changed["items"][2]["media_id"])
    assert len(service.detail(created["generation_id"])["result"]["assets"]) == 4
    assert len(flow.provider.calls) == 1
