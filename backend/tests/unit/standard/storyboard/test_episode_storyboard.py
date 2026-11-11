import pytest

from short_drama.core.exceptions import BusinessError
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.generations.admission.generation import AIGenerationService
from tests.support.generation_fixtures import config, generation_session, settings
from tests.unit.standard.storyboard.test_project_storyboard import setup_storyboard


def exercise_episode_crud(session):
    project_id, _ = setup_storyboard(session)
    service = ProjectStoryboardService(session)
    version, shots = "1", {1: [], 2: []}
    for episode in (1, 2, 1, 2):
        result = service.create(
            project_id,
            {
                "storyboard_version": version,
                "episode_number": episode,
                "script": f"episode-{episode}",
            },
            f"episode-{episode}-{version}",
        )
        version = result["storyboard_version"]
        shots[episode].append(result["shot"])
        assert result["shot"]["episode_number"] == episode
    untouched = service.list(project_id, episode_number=1)["items"]
    service.reorder(
        project_id,
        {
            "storyboard_version": version,
            "episode_number": 2,
            "shot_ids": [shot["id"] for shot in reversed(shots[2])],
        },
    )
    page = service.list(project_id, episode_number=2)
    assert [shot["position"] for shot in page["items"]] == [1, 2]
    assert page["items"][0]["id"] == shots[2][1]["id"]
    with pytest.raises(BusinessError):
        service.reorder(
            project_id,
            {
                "storyboard_version": page["storyboard_version"],
                "episode_number": 2,
                "shot_ids": [shot["id"] for shot in untouched],
            },
        )
    service.move(
        project_id,
        page["items"][0]["id"],
        {"storyboard_version": page["storyboard_version"], "direction": 1},
    )
    page = service.list(project_id, episode_number=2)
    shot = page["items"][0]
    updated = service.update(
        project_id, shot["id"], {"row_version": shot["row_version"], "script": "updated"}
    )
    service.delete(
        project_id,
        shot["id"],
        {
            "row_version": updated["shot"]["row_version"],
            "storyboard_version": updated["storyboard_version"],
        },
    )
    assert service.list(project_id, episode_number=1)["items"] == untouched
    assert [shot["position"] for shot in service.list(project_id, episode_number=2)["items"]] == [1]


def test_two_episodes_keep_crud_and_ordering_separate():
    with generation_session() as session:
        exercise_episode_crud(session)


def test_local_script_snapshot_generates_without_saved_script_and_filters_history():
    with generation_session() as session:
        config(session, "text")
        project, _ = setup_storyboard(session)
        service = AIGenerationService(session, settings)
        for episode in (1, 2):
            task, _ = service.create(
                "text",
                {
                    "source": {
                        "scene": "script_shots",
                        "project_id": str(project),
                        "content_version": "1",
                        "episode_number": episode,
                        "script_text": f"本机第{episode}集正文",
                    }
                },
                f"local-{episode}",
            )
            detail = service.detail(task["generation_id"])
            assert detail["source_snapshot"]["content"] == f"本机第{episode}集正文"
            assert detail["source_snapshot"]["episode_number"] == episode
        page = service.list(
            filters={"project_id": project, "source_scene": "script_shots", "episode_number": 2}
        )
        assert page["total"] == 1
        assert page["items"][0]["source"]["episode_number"] == 2


def exercise_local_result(session, mode):
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.generations.admission.business import GenerationBusinessService

    config(session, "text")
    project, _ = setup_storyboard(session)
    board = ProjectStoryboardService(session)
    board.create(project, {"storyboard_version": "1", "script": "keep"}, "keep")
    board.create(project, {"storyboard_version": "2", "episode_number": 2, "script": "old"}, "old")
    before = board.list(project)["items"]
    generations = AIGenerationService(session, settings)
    task, _ = generations.create(
        "text",
        {
            "source": {
                "scene": "script_shots",
                "project_id": str(project),
                "content_version": "1",
                "episode_number": 2,
                "script_text": "local source",
            }
        },
        "apply-local",
    )
    assert generations.list(filters={"project_id": project, "episode_number": 2})["total"] == 1
    assert generations.list(filters={"project_id": project, "episode_number": 1})["total"] == 0
    with session.begin():
        stored = session.get(AsyncTask, int(task["generation_id"]))
        from short_drama.service.base import utcnow

        stored.status = "succeeded"
        stored.finished_at = utcnow()
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == stored.id)
        )
        record.response_data = {
            "business_result": {
                "kind": "script_shots",
                "shots": [{"script": "new", "duration_ms": 3000, "asset_ids": []}],
                "applied": None,
            }
        }
    result = GenerationBusinessService(session).apply_storyboard(
        project,
        task["generation_id"],
        {
            "mode": mode,
            "content_version": "1",
            "storyboard_version": "3",
            "confirm_replace": mode == "replace",
        },
    )
    assert result["shot_ids"]
    assert board.list(project)["items"] == before
    assert [shot["script"] for shot in board.list(project, episode_number=2)["items"]] == (
        ["old", "new"] if mode == "append" else ["new"]
    )


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_local_script_result_applies_only_to_its_episode(mode):
    with generation_session() as session:
        exercise_local_result(session, mode)


def test_video_uses_shot_script_once_and_ignores_old_video_text():
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from tests.unit.standard.shot_video.test_shot_video_generation import (
        current,
        request,
        setup_video,
    )

    with generation_session() as session:
        flow = setup_video(session)
        shot = current(flow)
        flow.storyboard.update(
            flow.project,
            shot["id"],
            {"row_version": shot["row_version"], "video_prompt": "old video prompt"},
        )
        shot = current(flow)
        draft = UserCreationDraftService(session).create_for_scope(
            flow.project,
            {
                "object_id": shot["id"],
                "purpose": "storyboard_video",
                "input_text": "old private video text",
                "model_config_id": "1",
                "video_references": [],
            },
        )
        payload = request(shot)
        payload["source"].update(draft_id=draft["id"], draft_version=draft["draft_version"])
        task, _ = flow.generations.create("video", payload, "single-video-text")
        prompt = flow.generations.detail(task["generation_id"])["effective_prompt"]
        assert prompt.count(shot["script"]) == 1
        assert "old video prompt" not in prompt
        assert "old private video text" not in prompt


def test_image_staleness_tracks_context_changes_and_manual_images_stay_current():
    from tests.unit.standard.shot_video.test_shot_video_generation import current, setup_video

    with generation_session() as session:
        flow = setup_video(session)
        shot = current(flow)
        assert shot["image"]["is_stale"] is False
        updated = flow.storyboard.update(
            flow.project, shot["id"], {"row_version": shot["row_version"], "script": "changed"}
        )["shot"]
        assert updated["image"]["is_stale"] is True


def test_private_image_selection_overrides_saved_shot_references():
    from short_drama.domain import MediaFile, ShotScript
    from tests.unit.shared.creation.test_user_creation_drafts import image_request, setup_draft

    with generation_session() as session:
        flow = setup_draft(session)
        with session.begin():
            session.add(
                MediaFile(
                    id=701,
                    project_id=flow.project,
                    format_code="image/png",
                    storage_locator="minio://images/old.png",
                    original_name="old",
                )
            )
            session.get(ShotScript, int(flow.shot["id"])).reference_media_ids = ["701"]
        flow.shot = flow.storyboard.get(flow.project, flow.shot["id"])["shot"]
        draft = flow.drafts.create_for_scope(
            flow.project,
            {
                "object_id": flow.shot["id"],
                "purpose": "storyboard_image",
                "model_config_id": "1",
                "reference_media_ids": [],
            },
        )
        task, _ = flow.generations.create(
            "image", image_request(flow, draft), "explicit-empty-image"
        )
        assert flow.generations.detail(task["generation_id"])["input"]["reference_media_ids"] == []


def test_image_staleness_uses_generation_snapshot_after_manual_adoption():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, MediaAsset, MediaFile, ShotImage
    from short_drama.service.creation.storyboard.images.image import ShotImageService
    from tests.unit.standard.shot_video.test_shot_video_generation import current, setup_video

    with generation_session() as session:
        flow = setup_video(session)
        config(session, "image", identifier=2)
        shot = current(flow)
        task, _ = flow.generations.create(
            "image",
            {
                "config_id": "2",
                "source": {
                    "scene": "shot_image",
                    "shot_id": shot["id"],
                    "layout": "single",
                    "context_mode": "saved",
                    "row_version": shot["row_version"],
                    "context_hash": shot["context_hash"],
                },
                "input": {"prompt": ""},
                "parameters": {"resolution": "2K"},
            },
            "image-source",
        )
        updated = flow.storyboard.update(
            flow.project, shot["id"], {"row_version": shot["row_version"], "script": "new script"}
        )["shot"]
        with session.begin():
            record = session.scalar(
                select(AIGenerationRecord).where(
                    AIGenerationRecord.task_id == int(task["generation_id"])
                )
            )
            image = session.scalar(select(ShotImage))
            image_id = image.id
            session.add(
                MediaFile(
                    id=702,
                    project_id=flow.project,
                    format_code="image/png",
                    storage_locator="minio://images/generated.png",
                    original_name="generated",
                )
            )
            session.add(
                MediaAsset(
                    id=703,
                    record_id=record.id,
                    output_index=1,
                    media_id=702,
                    media_type="image",
                    name="old source",
                    row_version=1,
                )
            )
        ShotImageService(session).update(
            image_id, {"media_id": "702", "context_hash": updated["context_hash"]}
        )
        assert current(flow)["image"]["is_stale"] is True


def exercise_assistant_episode_ordering(session, first_episode_count, operation):
    from types import SimpleNamespace

    from short_drama.domain import Project, ShotScript
    from short_drama.service.assistant.operations.standard import AssistantStandardService
    from short_drama.service.assistant.undo.undo import restore_standard_locked

    project_id, _ = setup_storyboard(session)
    board = ProjectStoryboardService(session)
    version = "1"
    for index, episode in enumerate([1] * first_episode_count + [2] * 3):
        result = board.create(
            project_id,
            {"storyboard_version": version, "episode_number": episode, "script": f"shot-{index}"},
            f"assistant-episode-{index}",
        )
        version = result["storyboard_version"]
    first = board.list(project_id)["items"]
    second = board.list(project_id, episode_number=2)["items"]
    identifiers = [shot["id"] for shot in second]
    if operation == "delete":
        action = {"action": "delete_shot", "shot": identifiers[1], "row_version": "1"}
    else:
        action = {
            "action": "reorder_shots",
            "shots": [identifiers[2], identifiers[0]],
            "versions": {identifiers[2]: "1", identifiers[0]: "1"},
        }
    with session.begin():
        result = AssistantStandardService(session).apply_locked(
            project_id,
            {"storyboard_version": version, "actions": [action]},
            owner_user_id=1,
            operation_id=99001,
            allowed_shot_ids=identifiers,
        )
    changed = board.list(project_id, episode_number=2)["items"]
    assert board.list(project_id)["items"] == first
    assert [shot["position"] for shot in changed] == (
        [1, 2] if operation == "delete" else [1, 2, 3]
    )
    if operation == "reorder":
        assert [shot["id"] for shot in changed] == list(reversed(identifiers))
    if operation == "undo":
        changes = {item["id"]: item for item in result["changes"]}
        with session.begin():
            rows = {key: session.get(ShotScript, int(key)) for key in changes}
            project = session.get(Project, project_id)
            restore_standard_locked(
                SimpleNamespace(
                    session=session, settings=settings, _actor=lambda: SimpleNamespace(user_id=1)
                ),
                project,
                rows,
                changes,
                set(changes),
                99002,
            )
        restored = board.list(project_id, episode_number=2)["items"]
        assert [shot["id"] for shot in restored] == identifiers
        assert [shot["position"] for shot in restored] == [1, 2, 3]
        assert board.list(project_id)["items"] == first


@pytest.mark.parametrize("first_episode_count", [0, 1])
@pytest.mark.parametrize("operation", ["delete", "reorder", "undo"])
def test_assistant_existing_shots_keep_episode_ordering(first_episode_count, operation):
    with generation_session() as session:
        exercise_assistant_episode_ordering(session, first_episode_count, operation)


def test_assistant_rejects_cross_episode_reordering():
    from short_drama.core.exceptions import WorkflowError
    from short_drama.service.assistant.operations.standard import AssistantStandardService

    with generation_session() as session:
        project_id, _ = setup_storyboard(session)
        board = ProjectStoryboardService(session)
        first = board.create(project_id, {"storyboard_version": "1"}, "cross-first")["shot"]
        second = board.create(
            project_id, {"storyboard_version": "2", "episode_number": 2}, "cross-second"
        )["shot"]
        with pytest.raises(WorkflowError) as error, session.begin():
            AssistantStandardService(session).apply_locked(
                project_id,
                {
                    "storyboard_version": "3",
                    "actions": [
                        {
                            "action": "reorder_shots",
                            "shots": [second["id"], first["id"]],
                            "versions": {first["id"]: "1", second["id"]: "1"},
                        }
                    ],
                },
                owner_user_id=1,
                operation_id=99003,
                allowed_shot_ids=[first["id"], second["id"]],
            )
        assert error.value.code == "assistant_cross_episode_reorder"
        assert board.list(project_id)["items"] == [first]
        assert board.list(project_id, episode_number=2)["items"] == [second]


@pytest.mark.parametrize("duration_ms", [15000, 3600000])
def test_manual_shots_support_whole_second_duration_beyond_split_suggestions(duration_ms):
    with generation_session() as session:
        project, _ = setup_storyboard(session)
        board = ProjectStoryboardService(session)
        created = board.create(
            project, {"storyboard_version": "1", "duration_ms": duration_ms}, "long-shot"
        )
        assert created["shot"]["duration_ms"] == duration_ms
        updated = board.update(
            project, created["shot"]["id"], {"row_version": "1", "duration_ms": 6000}
        )
        assert updated["shot"]["duration_ms"] == 6000


def test_video_duration_uses_shot_only_despite_old_shared_and_private_overrides():
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from tests.unit.standard.shot_video.test_shot_video_generation import (
        current,
        request,
        setup_video,
    )

    with generation_session() as session:
        flow = setup_video(session)
        shot = current(flow)
        shot = flow.storyboard.update(
            flow.project,
            shot["id"],
            {
                "row_version": shot["row_version"],
                "duration_ms": 6000,
                "video_settings": {"resolution": "720p", "duration_ms": 3000},
            },
        )["shot"]
        draft = UserCreationDraftService(session).create_for_scope(
            flow.project,
            {
                "object_id": shot["id"],
                "purpose": "storyboard_video",
                "model_config_id": "1",
                "video_settings": {"resolution": "480p", "duration_ms": 7000},
                "video_references": [],
            },
        )
        body = request(shot)
        body["source"].update(draft_id=draft["id"], draft_version=draft["draft_version"])
        task, _ = flow.generations.create("video", body, "duration-single-source")
        detail = flow.generations.detail(task["generation_id"])
        assert detail["parameters"]["duration_ms"] == 6000
        assert detail["parameters"]["resolution"] == "480p"
        assert detail["source_snapshot"]["video_duration_ms"] == 6000
        assert "本次视频时长：6 秒" in detail["effective_prompt"]
        changed = flow.storyboard.update(
            flow.project,
            shot["id"],
            {
                "row_version": shot["row_version"],
                "video_settings": {"resolution": "720p", "duration_ms": 9000},
            },
        )["shot"]
        assert changed["video_context_hash"] == shot["video_context_hash"]


def test_result_preview_dto_accepts_a_whole_second_long_shot():
    from short_drama.schemas.creation.storyboard.management.storyboard import StoryboardResultShot

    shot = StoryboardResultShot.model_validate(
        {
            "position": 1,
            "title": "long shot",
            "script": "hold",
            "duration_ms": 15000,
            "source_excerpt": "hold",
            "story_beat": "hold",
            "asset_ids": [],
            "assets": [],
        }
    )
    assert shot.duration_ms == 15000


@pytest.mark.parametrize("duration_ms", [1500, 3601000])
def test_manual_shots_reject_non_whole_seconds_and_over_one_hour(duration_ms):
    from pydantic import ValidationError

    from short_drama.schemas.creation.storyboard.management.storyboard import StoryboardCreate

    with pytest.raises(ValidationError):
        StoryboardCreate.model_validate({"storyboard_version": "1", "duration_ms": duration_ms})


def test_long_shot_still_requires_the_selected_video_model_to_support_its_duration():
    from short_drama.core.exceptions import GenerationRequestError
    from tests.unit.standard.shot_video.test_shot_video_generation import (
        current,
        request,
        setup_video,
    )

    with generation_session() as session:
        flow = setup_video(session)
        shot = current(flow)
        shot = flow.storyboard.update(
            flow.project,
            shot["id"],
            {"row_version": shot["row_version"], "duration_ms": 16000},
        )["shot"]
        with pytest.raises(GenerationRequestError) as error:
            flow.generations.create("video", request(shot), "unsupported-shot-duration")
        assert error.value.code == "generation_unsupported_parameters"
