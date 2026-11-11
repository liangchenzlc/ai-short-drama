"""Workspace shot behavior; real MySQL owns FK and locking evidence."""

from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench


def test_asset_deletion_unlinks_active_shots_instead_of_rejecting_them():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        asset = new_asset(session, project, kind="prop", name="红伞")
        board = ProjectStoryboardService(session)
        shot = new_shot(session, project, episode, asset_ids=[asset.id])
        AssetLibraryService(session).delete(
            project.id, project.active_workspace_id, asset.id, asset.row_version
        )
        changed = board.get(project.id, project.active_workspace_id, episode.id, shot.id)
        assert changed.asset_ids == []
        assert changed.row_version == shot.row_version + 1


def test_shot_edit_does_not_advance_the_collection_version():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        board = ProjectStoryboardService(session)
        shot = new_shot(session, project, episode)
        before = board.list(project.id, project.active_workspace_id, episode.id)
        updated = board.update(
            project.id,
            project.active_workspace_id,
            episode.id,
            shot.id,
            {"row_version": 1, "script": "林晚撑伞"},
        )
        assert updated.row_version == 2
        assert (
            board.list(project.id, project.active_workspace_id, episode.id).shots_version
            == before.shots_version
        )


def test_legacy_assistant_storyboard_read_requires_stable_episode_scope():
    import pytest

    from short_drama.core.exceptions import WorkflowError
    from short_drama.schemas.assistant.operations.projects import ReadProjectCollection
    from short_drama.service.assistant.operations.projects import read_storyboard_locked

    with generation_session() as session:
        project = new_workbench(session)
        with session.begin(), pytest.raises(WorkflowError) as error:
            read_storyboard_locked(
                session, None, ReadProjectCollection(project_id=project.id), None, None
            )
        assert error.value.code == "storyboard_source_unavailable"
        assert error.value.status_code == 409


def current_media(session, project, shot):
    from short_drama.domain import MediaFile, ShotImage, ShotVideo
    from short_drama.service.base import utcnow
    from short_drama.utils.snowflake import next_id

    image_id, video_id = next_id(), next_id()
    now = utcnow()
    with session.begin():
        session.add_all(
            [
                MediaFile(
                    id=image_id,
                    project_id=project.id,
                    format_code="image/png",
                    storage_locator=f"minio://images/{image_id}.png",
                    original_name="image",
                    created_at=now,
                    updated_at=now,
                ),
                MediaFile(
                    id=video_id,
                    project_id=project.id,
                    format_code="video/mp4",
                    storage_locator=f"minio://videos/{video_id}.mp4",
                    original_name="video",
                    duration_ms=3000,
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        session.flush()
        image = ShotImage(
            id=next_id(),
            project_id=project.id,
            shot_id=shot.id,
            media_id=image_id,
            layout="single",
            resolution="2K",
            prompt="",
            state="confirmed",
            created_at=now,
            updated_at=now,
        )
        video = ShotVideo(
            id=next_id(),
            project_id=project.id,
            shot_id=shot.id,
            media_id=video_id,
            duration=3000,
            resolution="720p",
            prompt="",
            state="confirmed",
            created_at=now,
            updated_at=now,
        )
        session.add_all([image, video])
    return image.id, video.id, image_id, video_id


def test_cover_skips_imageless_first_shot_and_uses_episode_order():
    from short_drama.dao.projects.management.project import ProjectDAO

    with generation_session() as session:
        p = new_workbench(session)
        first, second = new_episode(session, p), new_episode(session, p)
        new_shot(session, p, first)
        later = new_shot(session, p, first)
        other_episode = new_shot(session, p, second)
        current_media(session, p, other_episode)
        _, _, expected, _ = current_media(session, p, later)
        with session.begin():
            assert ProjectDAO(session).covers([p.id])[p.id].id == expected


def test_deleted_shot_media_slots_are_preserved_but_hidden():
    from sqlalchemy import select

    from short_drama.domain import ShotImage, ShotVideo

    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p)
        shot = new_shot(session, p, episode)
        image, video, _, _ = current_media(session, p, shot)
        ProjectStoryboardService(session).delete(
            p.id,
            p.active_workspace_id,
            episode.id,
            shot.id,
            row_version=1,
            shots_version=2,
        )
        with session.begin():
            assert session.scalar(select(ShotImage).where(ShotImage.id == image)) is None
            assert session.scalar(select(ShotVideo).where(ShotVideo.id == video)) is None
            assert (
                session.connection().scalar(
                    select(ShotImage.__table__.c.id).where(ShotImage.__table__.c.id == image)
                )
                == image
            )
            assert (
                session.connection().scalar(
                    select(ShotVideo.__table__.c.id).where(ShotVideo.__table__.c.id == video)
                )
                == video
            )


def test_legacy_script_shots_admission_stops_before_task_creation():
    import pytest
    from sqlalchemy import func, select

    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.generations.admission.generation import AIGenerationService
    from tests.support.generation_fixtures import config, settings

    with generation_session() as session:
        p = new_workbench(session)
        config(session, "text")
        with pytest.raises(WorkflowError) as error:
            AIGenerationService(session, settings).create(
                "text",
                {
                    "source": {
                        "scene": "script_shots",
                        "project_id": str(p.id),
                        "content_version": "1",
                        "episode_number": 1,
                        "script_text": "a saved source",
                    }
                },
                "legacy-scoped-shot",
            )
        assert error.value.code == "storyboard_source_unavailable"
        with session.begin():
            assert session.scalar(select(func.count()).select_from(AsyncTask)) == 0
            assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0


def exercise_asset_deletion(session):
    from short_drama.service.creation.subjects.subject import SubjectService
    from tests.support.workbench_fixtures import new_subject

    p = new_workbench(session)
    a, b = new_episode(session, p), new_episode(session, p)
    subject = new_subject(session, p, kind="prop", name="shared")
    asset = new_asset(session, p, kind="prop", name="red", subject_id=subject.id)
    keep = new_asset(session, p, kind="scene", name="station")
    first = new_shot(session, p, a, asset_ids=[asset.id, keep.id])
    second = new_shot(session, p, b, asset_ids=[asset.id])
    current_media(session, p, first)
    board = ProjectStoryboardService(session)
    before = board.get(p.id, p.active_workspace_id, a.id, first.id)
    AssetLibraryService(session).delete(p.id, p.active_workspace_id, asset.id, 1)
    changed = board.get(p.id, p.active_workspace_id, a.id, first.id)
    assert changed.asset_ids == [keep.id] and changed.row_version == first.row_version + 1
    assert changed.image == before.image and changed.video == before.video
    assert board.get(p.id, p.active_workspace_id, b.id, second.id).row_version == 2
    assert board.list(p.id, p.active_workspace_id, a.id).shots_version == 2
    assert board.list(p.id, p.active_workspace_id, b.id).shots_version == 2
    assert SubjectService(session).get(p.id, p.active_workspace_id, subject.id).id == subject.id
    assert AssetLibraryService(session).list(p.id, p.active_workspace_id)["total"] == 1


def test_asset_deletion_preserves_media_subjects_and_both_episode_tokens():
    with generation_session() as session:
        exercise_asset_deletion(session)


def exercise_episode_deletion(session):
    import pytest
    from sqlalchemy import select

    from short_drama.core.exceptions import NotFound
    from short_drama.dao.projects.management.project import ProjectDAO
    from short_drama.domain import ShotAsset, ShotImage, ShotScript, ShotVideo
    from short_drama.service.creation.assembly.document.assembly import ProjectAssemblyService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService

    p = new_workbench(session)
    first, second = new_episode(session, p), new_episode(session, p)
    asset = new_asset(session, p, kind="prop", name="keep")
    a = new_shot(session, p, first, asset_ids=[asset.id])
    b = new_shot(session, p, first, asset_ids=[asset.id])
    kept = new_shot(session, p, second)
    image, video, _, _ = current_media(session, p, a)
    episodes = EpisodeService(session)
    page = episodes.list(p.id, p.active_workspace_id)
    episodes.delete(
        p.id, p.active_workspace_id, first.id, row_version=1, episodes_version=page.episodes_version
    )
    board = ProjectStoryboardService(session)
    with pytest.raises(NotFound):
        board.list(p.id, p.active_workspace_id, first.id)
    with pytest.raises(NotFound):
        board.get(p.id, p.active_workspace_id, first.id, a.id)
    assert board.list(p.id, p.active_workspace_id, second.id).items == [kept]
    assert episodes.get(p.id, p.active_workspace_id, second.id).position == 1
    assert AssetLibraryService(session).get(p.id, p.active_workspace_id, asset.id).id == asset.id
    with session.begin():
        assert ProjectDAO(session).covers([p.id]) == {}
        project = board.lock_project(p.id, for_update=False)
        assert list(ProjectAssemblyService(session)._sources(project)) == [kept.id]
        assert session.scalar(select(ShotAsset).where(ShotAsset.shot_id.in_([a.id, b.id]))) is None
        raw = session.connection()
        assert (
            raw.scalar(select(ShotImage.__table__.c.id).where(ShotImage.__table__.c.id == image))
            == image
        )
        assert (
            raw.scalar(select(ShotVideo.__table__.c.id).where(ShotVideo.__table__.c.id == video))
            == video
        )
        removed = raw.execute(
            select(ShotScript.__table__.c.row_version, ShotScript.__table__.c.deleted_at).where(
                ShotScript.__table__.c.id.in_([a.id, b.id])
            )
        ).all()
        assert len(removed) == 2 and all(version == 2 and deleted for version, deleted in removed)


def test_episode_deletion_removes_its_shots_links_cover_and_preview_only():
    with generation_session() as session:
        exercise_episode_deletion(session)


def test_assistant_asset_deletion_uses_the_same_unlinking_rule():
    from short_drama.service.assistant.operations.standard import AssistantStandardService

    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p)
        asset = new_asset(session, p, kind="prop", name="umbrella")
        shot = new_shot(session, p, episode, asset_ids=[asset.id])
        with session.begin():
            result = AssistantStandardService(session).apply_locked(
                p.id,
                {
                    "actions": [
                        {"action": "delete_asset", "asset": str(asset.id), "row_version": "1"},
                    ]
                },
                owner_user_id=1,
                operation_id=99001,
                allowed_asset_ids=[asset.id],
            )
        changed = ProjectStoryboardService(session).get(
            p.id, p.active_workspace_id, episode.id, shot.id
        )
        assert changed.asset_ids == [] and changed.row_version == 2
        assert {(item["kind"], item["id"]) for item in result["changes"]} == {
            ("asset", str(asset.id)),
            ("shot", str(shot.id)),
        }


def switch_workspace(session, project):
    from short_drama.domain import Project, ProjectWorkspace
    from short_drama.service.base import utcnow
    from short_drama.utils.snowflake import next_id

    with session.begin():
        stored = session.get(Project, project.id, with_for_update=True)
        old = session.get(ProjectWorkspace, stored.active_workspace_id)
        old.archived_at = utcnow()
        now = utcnow()
        workspace = ProjectWorkspace(
            id=next_id(),
            project_id=project.id,
            sequence=old.sequence + 1,
            episodes_version=1,
            created_at=now,
            updated_at=now,
        )
        session.add(workspace)
        session.flush()
        stored.active_workspace_id = workspace.id
    return project.model_copy(update={"active_workspace_id": workspace.id})


def test_asset_set_rejects_cross_workspace_deleted_and_nested_targets():
    import pytest
    from pydantic import ValidationError

    from short_drama.core.exceptions import NotFound, WorkflowError
    from short_drama.service.creation.storyboard.references.asset import ShotAssetService

    with generation_session() as session:
        old = new_workbench(session)
        old_episode = new_episode(session, old)
        old_asset = new_asset(session, old, kind="prop", name="old")
        old_shot = new_shot(session, old, old_episode, asset_ids=[old_asset.id])
        p = switch_workspace(session, old)
        episode, other = new_episode(session, p), new_episode(session, p)
        shot = new_shot(session, p, episode)
        asset = new_asset(session, p, kind="prop", name="new")
        service = ShotAssetService(session)
        for asset_ids in ([old_asset.id], [999], [asset.id, old_asset.id]):
            with pytest.raises(NotFound):
                service.replace(
                    p.id,
                    p.active_workspace_id,
                    episode.id,
                    shot.id,
                    {"row_version": 1, "asset_ids": asset_ids},
                )
        with pytest.raises(ValidationError):
            service.replace(
                p.id,
                p.active_workspace_id,
                episode.id,
                shot.id,
                {"row_version": 1, "asset_ids": [asset.id, asset.id]},
            )
        with pytest.raises(NotFound):
            service.replace(
                p.id, p.active_workspace_id, other.id, shot.id, {"row_version": 1, "asset_ids": []}
            )
        changed = service.replace(
            p.id,
            p.active_workspace_id,
            episode.id,
            shot.id,
            {"row_version": 1, "asset_ids": [asset.id]},
        )
        assert changed.asset_ids == [asset.id] and changed.row_version == 2
        assert (
            service.replace(
                p.id,
                p.active_workspace_id,
                episode.id,
                shot.id,
                {"row_version": 2, "asset_ids": [asset.id]},
            )
            == changed
        )
        with pytest.raises(WorkflowError) as stale:
            service.replace(
                p.id,
                p.active_workspace_id,
                episode.id,
                shot.id,
                {"row_version": 1, "asset_ids": []},
            )
        assert stale.value.status_code == 409
        AssetLibraryService(session).delete(p.id, p.active_workspace_id, asset.id, 1)
        with pytest.raises(NotFound):
            service.replace(
                p.id,
                p.active_workspace_id,
                episode.id,
                shot.id,
                {"row_version": 3, "asset_ids": [asset.id]},
            )
        assert (
            ProjectStoryboardService(session).get(
                old.id, old.active_workspace_id, old_episode.id, old_shot.id
            )
            == old_shot
        )
        with pytest.raises(WorkflowError) as archived:
            service.replace(
                old.id,
                old.active_workspace_id,
                old_episode.id,
                old_shot.id,
                {"row_version": 1, "asset_ids": []},
            )
        assert archived.value.code == "workspace_archived"
        with pytest.raises(NotFound):
            service.replace(
                old.id,
                old.active_workspace_id,
                episode.id,
                old_shot.id,
                {"row_version": 1, "asset_ids": []},
            )


def test_shot_creation_replay_never_resurrects_deleted_shots():
    import pytest

    from short_drama.core.exceptions import WorkflowError

    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p)
        service = ProjectStoryboardService(session)
        payload = {"shots_version": 1, "script": ""}
        first, created = service.create(
            p.id, p.active_workspace_id, episode.id, payload, idempotency_key="first"
        )
        again, replayed = service.create(
            p.id, p.active_workspace_id, episode.id, payload, idempotency_key="first"
        )
        assert created and not replayed and first == again
        service.delete(
            p.id, p.active_workspace_id, episode.id, first.shot.id, row_version=1, shots_version=2
        )
        with pytest.raises(WorkflowError) as removed:
            service.create(
                p.id, p.active_workspace_id, episode.id, payload, idempotency_key="first"
            )
        assert removed.value.code == "shot_creation_removed"
        assert service.list(p.id, p.active_workspace_id, episode.id).total == 0


def test_existing_shot_image_and_video_admission_use_stable_membership():
    from short_drama.service.generations.admission.generation import AIGenerationService
    from tests.support.generation_fixtures import config, settings

    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p)
        shot = new_shot(session, p, episode, script="hold", details={"camera_angle": "low"})
        config(session, "image", identifier=1)
        config(session, "video", identifier=2)
        generations = AIGenerationService(session, settings)
        image, _ = generations.create(
            "image",
            {
                "config_id": "1",
                "source": {
                    "scene": "shot_image",
                    "shot_id": str(shot.id),
                    "layout": "single",
                    "context_mode": "saved",
                    "row_version": "1",
                    "context_hash": shot.context_hash,
                },
                "input": {"prompt": ""},
                "parameters": {"resolution": "2K"},
            },
            "stable-image",
        )
        image_read = generations.detail(image["generation_id"])
        assert image_read["source"]["workspace_id"] == str(p.active_workspace_id)
        assert image_read["source"]["episode_id"] == str(episode.id)
        assert image_read["source_snapshot"]["episode_id"] == str(episode.id)
        assert "episode_number" not in image_read["source"]
        video, _ = generations.create(
            "video",
            {
                "config_id": "2",
                "source": {
                    "scene": "shot_video",
                    "shot_id": str(shot.id),
                    "row_version": "1",
                    "context_hash": shot.video_context_hash,
                },
                "parameters": {"resolution": "720p", "duration_ms": 3000},
            },
            "stable-video",
        )
        video_read = generations.detail(video["generation_id"])
        assert video_read["source"]["episode_id"] == str(episode.id)
        assert video_read["source_snapshot"]["workspace_id"] == str(p.active_workspace_id)


def test_legacy_successful_result_stays_readable_and_cannot_be_adopted():
    import pytest
    from sqlalchemy import select

    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.base import utcnow
    from short_drama.service.generations.admission.business import GenerationBusinessService
    from short_drama.service.generations.admission.generation import AIGenerationService
    from tests.support.generation_fixtures import config, settings

    with generation_session() as session:
        p = new_workbench(session)
        config(session, "text")
        generations = AIGenerationService(session, settings)
        task, _ = generations.create(
            "text",
            {
                "project_id": str(p.id),
                "input": {"messages": [{"role": "user", "content": "original request"}]},
            },
            "raw-history",
        )
        task_id = int(task["generation_id"])
        with session.begin():
            stored = session.get(AsyncTask, task_id)
            stored.status, stored.finished_at = "succeeded", utcnow()
            record = session.scalar(
                select(AIGenerationRecord).where(AIGenerationRecord.task_id == task_id)
            )
            record.request_data = {
                **record.request_data,
                "source": {"scene": "script_shots", "project_id": str(p.id), "episode_number": 1},
                "source_snapshot": {"assets": [], "content": "raw original"},
            }
            record.text_content = "raw original success"
            record.response_data = {
                "business_result": {
                    "kind": "script_shots",
                    "shots": [
                        {
                            "script": "historic candidate",
                            "duration_ms": 3000,
                            "asset_ids": [],
                            "source_excerpt": "raw original",
                            "story_beat": "start",
                        }
                    ],
                    "applied": None,
                }
            }
        business = GenerationBusinessService(session)
        result = business.storyboard_result_page(p.id, task_id)
        assert result["items"][0]["script"] == "historic candidate"
        assert generations.detail(task_id)["status"] == "succeeded"
        with pytest.raises(WorkflowError) as unavailable:
            business.apply_storyboard(
                p.id, task_id, {"mode": "append", "content_version": "1", "storyboard_version": "1"}
            )
        assert unavailable.value.code == "storyboard_source_unavailable"
        assert business.storyboard_result_page(p.id, task_id) == result


def test_retained_assistant_updates_and_links_use_target_version_without_global_alias():
    import pytest

    from short_drama.core.exceptions import WorkflowError
    from short_drama.service.assistant.operations.standard import AssistantStandardService

    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p)
        shot = new_shot(session, p, episode)
        asset = new_asset(session, p, kind="prop", name="umbrella")
        with session.begin():
            AssistantStandardService(session).apply_locked(
                p.id,
                {
                    "storyboard_version": "999",
                    "actions": [
                        {
                            "action": "update_shot",
                            "shot": str(shot.id),
                            "patch": {"row_version": "1", "title": "updated"},
                        },
                    ],
                },
                owner_user_id=1,
                operation_id=99001,
                allowed_shot_ids=[shot.id],
            )
        with session.begin():
            AssistantStandardService(session).apply_locked(
                p.id,
                {
                    "storyboard_version": "999",
                    "actions": [
                        {
                            "action": "set_shot_assets",
                            "shot": str(shot.id),
                            "row_version": "2",
                            "assets": [str(asset.id)],
                        },
                    ],
                },
                owner_user_id=1,
                operation_id=99002,
                allowed_shot_ids=[shot.id],
                allowed_asset_ids=[asset.id],
            )
        board = ProjectStoryboardService(session)
        changed = board.get(p.id, p.active_workspace_id, episode.id, shot.id)
        assert (
            changed.title == "updated"
            and changed.asset_ids == [asset.id]
            and changed.row_version == 3
        )
        assert board.list(p.id, p.active_workspace_id, episode.id).shots_version == 2
        with pytest.raises(WorkflowError) as stale, session.begin():
            AssistantStandardService(session).apply_locked(
                p.id,
                {
                    "storyboard_version": "999",
                    "actions": [
                        {
                            "action": "update_shot",
                            "shot": str(shot.id),
                            "patch": {"row_version": "2", "title": "stale"},
                        },
                    ],
                },
                owner_user_id=1,
                operation_id=99003,
                allowed_shot_ids=[shot.id],
            )
        assert stale.value.code == "shot_version_conflict"
