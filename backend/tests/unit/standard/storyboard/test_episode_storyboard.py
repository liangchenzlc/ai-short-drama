import pytest
from pydantic import ValidationError

from short_drama.core.exceptions import BusinessError, NotFound, WorkflowError
from short_drama.domain import Project
from short_drama.schemas.creation.storyboard.management.storyboard import (
    StoryboardCreate,
    StoryboardOrder,
    StoryboardUpdate,
)
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench


def exercise_episode_crud(session):
    p = new_workbench(session)
    a, b = new_episode(session, p, script="A"), new_episode(session, p, script="B")
    a1, b1 = new_shot(session, p, a), new_shot(session, p, b)
    a2, b2 = new_shot(session, p, a), new_shot(session, p, b)
    board = ProjectStoryboardService(session)
    first = board.list(p.id, p.active_workspace_id, a.id)
    result = board.reorder(
        p.id,
        p.active_workspace_id,
        b.id,
        {
            "shots_version": 3,
            "shot_ids": [b2.id, b1.id],
        },
    )
    assert result.shots_version == 4
    assert board.list(p.id, p.active_workspace_id, a.id) == first
    second = board.list(p.id, p.active_workspace_id, b.id)
    assert [(shot.id, shot.position, shot.row_version) for shot in second.items] == [
        (b2.id, 1, 1),
        (b1.id, 2, 1),
    ]
    with pytest.raises(WorkflowError) as stale:
        board.reorder(
            p.id,
            p.active_workspace_id,
            b.id,
            {
                "shots_version": 3,
                "shot_ids": [b1.id, b2.id],
            },
        )
    assert stale.value.status_code == 409
    with pytest.raises(NotFound):
        board.reorder(
            p.id,
            p.active_workspace_id,
            b.id,
            {
                "shots_version": 4,
                "shot_ids": [a1.id, b1.id],
            },
        )
    with pytest.raises(BusinessError) as missing:
        board.reorder(
            p.id,
            p.active_workspace_id,
            b.id,
            {
                "shots_version": 4,
                "shot_ids": [b2.id],
            },
        )
    assert missing.value.status_code == 422
    updated = board.update(
        p.id,
        p.active_workspace_id,
        b.id,
        b2.id,
        {
            "row_version": 1,
            "script": "updated",
            "details": {"camera_angle": "low"},
        },
    )
    assert updated.row_version == 2
    assert (
        board.update(
            p.id,
            p.active_workspace_id,
            b.id,
            b2.id,
            {
                "row_version": 2,
                "script": "updated",
            },
        )
        == updated
    )
    assert EpisodeService(session).get(p.id, p.active_workspace_id, b.id).shots_version == 4
    board.delete(p.id, p.active_workspace_id, b.id, b2.id, row_version=2, shots_version=4)
    remaining = board.list(p.id, p.active_workspace_id, b.id)
    assert remaining.shots_version == 5
    assert [(shot.id, shot.position, shot.row_version) for shot in remaining.items] == [
        (b1.id, 1, 1)
    ]
    assert board.list(p.id, p.active_workspace_id, a.id) == first
    assert a2.episode_id == a.id
    with pytest.raises(NotFound):
        board.get(p.id, p.active_workspace_id, b.id, b2.id)


def test_two_stable_episodes_keep_crud_and_ordering_separate():
    with generation_session() as session:
        exercise_episode_crud(session)


@pytest.mark.parametrize("duration_ms", [1000, 15000, 3600000])
def test_manual_shots_keep_expected_duration_and_empty_source_excerpt(duration_ms):
    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p)
        shot = new_shot(session, p, episode, duration_ms=duration_ms)
        assert shot.duration_ms == duration_ms and shot.source_excerpt == ""
        assert shot.script == "" and shot.image is None and shot.video is None
        assert not shot.has_image and not shot.has_video
        assert shot.workspace_id == p.active_workspace_id and shot.episode_id == episode.id


def test_generated_locked_shots_preserve_the_real_source_excerpt():
    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p, script="the original source")
        board = ProjectStoryboardService(session)
        with session.begin():
            project = session.get(Project, p.id, with_for_update=True)
            generated = board.create_generated_locked(
                project,
                p.active_workspace_id,
                episode.id,
                [
                    {"script": "hold the scene", "source_excerpt": "the original source"},
                ],
            )
            identifier = generated[0].id
        shot = board.get(p.id, p.active_workspace_id, episode.id, identifier)
        assert shot.source_excerpt == "the original source"
        assert (
            EpisodeService(session).get(p.id, p.active_workspace_id, episode.id).shots_version == 2
        )


@pytest.mark.parametrize("duration_ms", [999, 1500, 3601000])
def test_shot_duration_rejects_invalid_or_partial_seconds(duration_ms):
    with pytest.raises(ValidationError):
        StoryboardCreate(shots_version="1", duration_ms=duration_ms)


def test_requests_reject_old_identity_details_and_duplicate_ordering():
    for payload in (
        {"shots_version": 1, "episode_number": 1},
        {"shots_version": 1, "kind": "scene"},
        {"shots_version": 1, "shot_size": "invalid"},
        {"shots_version": 1, "details": {"sound": "old mixed input"}},
        {"shots_version": 1, "source_excerpt": "invented manual source"},
        {"shots_version": 1, "script": "雨" * (1024 * 1024 // 3 + 1)},
    ):
        with pytest.raises(ValidationError):
            StoryboardCreate.model_validate(payload)
    assert len(StoryboardCreate(shots_version=1, script="a" * (1024 * 1024)).script) == 1024 * 1024
    with pytest.raises(ValidationError):
        StoryboardOrder(shots_version=1, shot_ids=["3", 3])
    with pytest.raises(ValidationError):
        StoryboardUpdate(row_version=1, asset_ids=[])


@pytest.mark.parametrize("operation", ["create_shot", "reorder_shots", "delete_shot"])
def test_legacy_assistant_structure_is_rejected_before_any_batch_changes(operation):
    from short_drama.service.assistant.operations.standard import AssistantStandardService
    from short_drama.service.creation.assets.management.library import AssetLibraryService

    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p)
        first, second = new_shot(session, p, episode), new_shot(session, p, episode)
        board = ProjectStoryboardService(session)
        before = board.list(p.id, p.active_workspace_id, episode.id)
        action = {
            "create_shot": {"action": "create_shot", "key": "new", "values": {}},
            "reorder_shots": {
                "action": "reorder_shots",
                "shots": [str(second.id), str(first.id)],
                "versions": {str(second.id): "1", str(first.id): "1"},
            },
            "delete_shot": {"action": "delete_shot", "shot": str(first.id), "row_version": "1"},
        }[operation]
        with pytest.raises(WorkflowError) as denied, session.begin():
            AssistantStandardService(session).apply_locked(
                p.id,
                {
                    "storyboard_version": "1",
                    "actions": [
                        {
                            "action": "create_asset",
                            "key": "untouched",
                            "values": {"kind": "prop", "name": "blocked"},
                        },
                        action,
                    ],
                },
                owner_user_id=1,
                operation_id=99001,
                allowed_shot_ids=[first.id, second.id],
            )
        assert denied.value.code == "assistant_creation_tools_deferred"
        assert board.list(p.id, p.active_workspace_id, episode.id) == before
        assert AssetLibraryService(session).list(p.id, p.active_workspace_id)["total"] == 0
