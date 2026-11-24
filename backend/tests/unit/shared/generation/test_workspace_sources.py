import pytest
from pydantic import ValidationError
from sqlalchemy import select

from short_drama.domain import AIGenerationRecord, EpisodeScriptRevision
from short_drama.schemas.generations.admission.generation import ScriptShotsSource
from short_drama.service.generations.admission.generation import AIGenerationService
from tests.support.generation_fixtures import config, generation_session, settings
from tests.support.workbench_fixtures import new_episode, new_workbench, saved_image_request


def test_deferred_assistant_storyboard_adoption_refuses_before_legacy_token_access():
    from types import SimpleNamespace

    from short_drama.agent.native.adoption import adopt_native_locked
    from short_drama.core.exceptions import WorkflowError

    with pytest.raises(WorkflowError) as unavailable:
        adopt_native_locked(
            None,
            None,
            SimpleNamespace(kind="storyboard_candidate"),
            {"native_review": {"mode": "append", "row_version": "1", "shots_version": "1"}},
        )
    assert unavailable.value.code == "storyboard_source_unavailable"


def finish_text(session, task, text):
    from sqlalchemy.orm import sessionmaker

    from short_drama.ai.types import GenerationResult
    from short_drama.core.config import Settings
    from short_drama.service.generations.execution.execution import GenerationExecutionService

    session.commit()
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    worker = GenerationExecutionService(factory, Settings(_env_file=None), object(), None)
    task_id = int(task["generation_id"])
    claimed, record, token = worker.store.claim_execution(task_id, 1)
    worker._store_result(
        claimed,
        record,
        1,
        token,
        GenerationResult(
            status="succeeded", adapter="openai_chat", text=text, finish_reason="stop"
        ),
    )
    from short_drama.domain import AsyncTask

    with factory() as reading:
        version = reading.get(AsyncTask, task_id).message_version
    worker.execute(task_id, version)
    session.expire_all()
    return AIGenerationService(session, settings).detail(task_id)


def test_script_shots_accepts_only_stable_saved_episode_source():
    source = ScriptShotsSource.model_validate(
        {
            "scene": "script_shots",
            "project_id": "1",
            "workspace_id": "2",
            "episode_id": "3",
            "row_version": "4",
        }
    )
    assert source.episode_id == 3
    with pytest.raises(ValidationError):
        ScriptShotsSource.model_validate({**source.model_dump(), "episode_number": 1})


def test_saved_episode_script_can_generate_storyboard_without_confirmed_project_script():
    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚在雨中展开信纸。")
        task, created = AIGenerationService(session, settings).create(
            "text",
            {
                "source": {
                    "scene": "script_shots",
                    "project_id": project.id,
                    "workspace_id": project.active_workspace_id,
                    "episode_id": episode.id,
                    "row_version": episode.row_version,
                }
            },
            "saved-episode-storyboard",
        )
        assert created
        record = session.scalar(select(AIGenerationRecord))
        assert record.task_id == int(task["generation_id"])
        assert record.request_data["source_snapshot"]["content"] == "林晚在雨中展开信纸。"
        assert record.request_data["source_snapshot"]["source_row_version"] == "1"
        assert record.request_data["source"]["episode_id"] == str(episode.id)


def test_unicode_selection_rewrite_updates_only_saved_episode_and_records_revision():
    from short_drama.service.creation.writing.episodes.episode import EpisodeService

    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="雨😀中林晚展开信纸。")
        other = new_episode(session, project, script="别集原文")
        task, _ = AIGenerationService(session, settings).create(
            "text",
            {
                "source": {
                    "scene": "script_rewrite",
                    "project_id": project.id,
                    "workspace_id": project.active_workspace_id,
                    "episode_id": episode.id,
                    "row_version": episode.row_version,
                    "start": 2,
                    "end": 5,
                    "selected_text": "中林晚",
                },
                "instructions": "改为夜景",
            },
            "unicode-rewrite",
        )
        detail = finish_text(session, task, "夜色里")
        assert detail["status"] == "succeeded"
        episodes = EpisodeService(session)
        assert (
            episodes.get(project.id, project.active_workspace_id, episode.id).script
            == "雨😀夜色里展开信纸。"
        )
        assert episodes.get(project.id, project.active_workspace_id, other.id).script == "别集原文"
        revision = session.scalar(select(EpisodeScriptRevision))
        assert revision.before_content == "雨😀中林晚展开信纸。"
        assert revision.source == "script_rewrite"


def test_late_rewrite_keeps_supplier_success_and_does_not_overwrite_new_script():
    from short_drama.service.creation.writing.episodes.episode import EpisodeService

    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚展开信纸。")
        task, _ = AIGenerationService(session, settings).create(
            "text",
            {
                "source": {
                    "scene": "script_rewrite",
                    "project_id": project.id,
                    "workspace_id": project.active_workspace_id,
                    "episode_id": episode.id,
                    "row_version": episode.row_version,
                    "start": 0,
                    "end": 2,
                    "selected_text": "林晚",
                },
                "instructions": "修改角色",
            },
            "late-rewrite",
        )
        EpisodeService(session).patch(
            project.id,
            project.active_workspace_id,
            episode.id,
            {"row_version": episode.row_version, "script": "后来保存的正文"},
        )
        detail = finish_text(session, task, "旅人")
        assert detail["status"] == "succeeded"
        assert session.scalar(select(AIGenerationRecord)).text_content == "旅人"
        session.commit()
        assert (
            EpisodeService(session).get(project.id, project.active_workspace_id, episode.id).script
            == "后来保存的正文"
        )


def switch_workspace(session, project, *, archive=True):
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
    from short_drama.service.projects.management.project import ProjectService

    current = ProjectService(session).get(project.id)
    saved = WorkspaceSettingsService(session).get(project.id, current.active_workspace_id)
    return WorkspaceService(session).create_workspace(
        project.id,
        {
            "project_row_version": current.row_version,
            "active_workspace_id": current.active_workspace_id,
            "settings_row_version": saved.row_version,
            "archive_current": archive,
        },
        idempotency_key=f"switch-{current.row_version}",
    )[0]


def finish_image(session, task, *, with_actor=False):
    import base64

    from sqlalchemy.orm import sessionmaker

    from short_drama.ai.types import GenerationResult
    from short_drama.core.config import Settings
    from short_drama.domain import AsyncTask
    from short_drama.service.generations.execution.execution import GenerationExecutionService
    from tests.unit.standard.assets.test_image_groups import Storage, pixels

    session.commit()
    factory = sessionmaker(
        bind=session.get_bind(),
        expire_on_commit=False,
        info={"actor": session.info["actor"]} if with_actor else {},
    )
    storage = Storage()
    worker = GenerationExecutionService(factory, Settings(_env_file=None), object(), storage)
    task_id = int(task["generation_id"])
    claimed, record, token = worker.store.claim_execution(task_id, 1)
    worker._store_result(
        claimed,
        record,
        1,
        token,
        GenerationResult(
            status="succeeded",
            adapter="ark_images.v1",
            outputs=[{"base64": base64.b64encode(pixels()).decode()}],
        ),
    )
    with factory() as reading:
        version = reading.get(AsyncTask, task_id).message_version
    worker.execute(task_id, version)
    session.expire_all()
    return AIGenerationService(session, settings).detail(task_id), storage


@pytest.mark.parametrize(
    "kind,change",
    [
        ("asset", "archive"),
        ("asset", "discard"),
        ("asset", "delete"),
        ("shot", "archive"),
        ("shot", "discard"),
        ("shot", "delete"),
        ("shot", "delete_episode"),
    ],
)
@pytest.mark.parametrize("with_actor", [False, True])
def test_late_image_success_keeps_private_output_without_mutating_invalid_business_target(
    kind, change, with_actor
):
    from short_drama.domain import Asset, ImageGroup, ImageGroupItem, MediaAsset, ShotImage
    from short_drama.service.creation.assets.management.library import AssetLibraryService
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from tests.support.workbench_fixtures import new_asset, new_shot

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚展开信纸。")
        target = (
            new_asset(session, project, kind="prop", name="信纸")
            if kind == "asset"
            else new_shot(session, project, episode, script="林晚展开信纸。")
        )
        source = {
            "scene": f"{kind}_image",
            "project_id": project.id,
            "workspace_id": project.active_workspace_id,
            f"{kind}_id": target.id,
            "row_version": target.row_version,
        }
        if kind == "shot":
            source.update(
                episode_id=episode.id,
                layout="single",
                context_mode="saved",
                context_hash=target.context_hash,
            )
        task, _ = AIGenerationService(session, settings).create(
            "image",
            saved_image_request(
                AIGenerationService(session, settings),
                {"input": {"prompt": "信纸特写，暖色侧光"}, "source": source},
            ),
            f"late-{kind}-{change}",
        )
        group = session.scalar(select(ImageGroup))
        group_id = group.id
        session.commit()
        if change in {"archive", "discard"}:
            switch_workspace(session, project, archive=change == "archive")
        elif change == "delete_episode":
            episodes = EpisodeService(session)
            page = episodes.list(project.id, project.active_workspace_id)
            episodes.delete(
                project.id,
                project.active_workspace_id,
                episode.id,
                row_version=episode.row_version,
                episodes_version=page.episodes_version,
            )
        elif kind == "asset":
            AssetLibraryService(session).delete(
                project.id, project.active_workspace_id, target.id, row_version=target.row_version
            )
        else:
            ProjectStoryboardService(session).delete(
                project.id,
                project.active_workspace_id,
                episode.id,
                target.id,
                row_version=target.row_version,
                shots_version=2,
            )
        detail, storage = finish_image(session, task, with_actor=with_actor)
        assert detail["status"] == "succeeded", detail
        assert len(storage.objects) == 1
        assert session.scalar(select(MediaAsset)).media_type == "image"
        # A detached connection verifies physical preservation without weakening ordinary access.
        with session.get_bind().connect() as raw:
            assert (
                raw.scalar(
                    select(ImageGroupItem.media_id).where(ImageGroupItem.group_id == group_id)
                )
                is None
            )
            assert (
                raw.scalar(select(Asset.media_id).where(Asset.id == target.id)) is None
                if kind == "asset"
                else raw.scalar(select(ShotImage.media_id).where(ShotImage.shot_id == target.id))
                is None
            )


def storyboard_task(session, project, episode, *, key="storyboard-result"):
    import json

    task, _ = AIGenerationService(session, settings).create(
        "text",
        {
            "source": {
                "scene": "script_shots",
                "project_id": project.id,
                "workspace_id": project.active_workspace_id,
                "episode_id": episode.id,
                "row_version": episode.row_version,
            }
        },
        key,
    )
    finish_text(
        session,
        task,
        json.dumps(
            {
                "shots": [
                    {
                        "title": "信纸",
                        "source_excerpt": "信纸",
                        "story_beat": "展开",
                        "script": "林晚展开信纸。",
                        "duration_ms": 3000,
                        "asset_ids": [],
                    }
                ]
            }
        ),
    )
    return int(task["generation_id"])


def test_storyboard_apply_uses_frozen_episode_and_current_collection_tokens():
    from short_drama.domain import ScriptShotRecord
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.generations.admission.business import GenerationBusinessService
    from tests.support.workbench_fixtures import new_shot

    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚展开信纸。")
        other = new_episode(session, project, script="另一集信纸")
        existing = new_shot(session, project, episode, script="先前镜头")
        generation_id = storyboard_task(session, project, episode)
        service = GenerationBusinessService(session)
        payload = {
            "mode": "replace",
            "row_version": episode.row_version,
            "shots_version": 2,
            "confirm_replace": True,
        }
        applied = service.apply_storyboard(project.id, generation_id, payload)
        assert applied["workspace_id"] == str(project.active_workspace_id)
        assert applied["episode_id"] == str(episode.id)
        assert applied["before_shots_version"] == "2"
        assert applied["after_shots_version"] == "3"
        assert not applied["already_applied"]
        replay = service.apply_storyboard(project.id, generation_id, payload)
        assert replay["already_applied"] and replay["shot_ids"] == applied["shot_ids"]
        shots = ProjectStoryboardService(session)
        page = shots.list(project.id, project.active_workspace_id, episode.id)
        assert [str(row.id) for row in page.items] == applied["shot_ids"]
        assert str(existing.id) not in applied["shot_ids"]
        assert shots.list(project.id, project.active_workspace_id, other.id).total == 0
        record = session.scalar(select(ScriptShotRecord))
        assert record.workspace_id == project.active_workspace_id
        assert record.episode_id == episode.id
        assert record.source_row_version == episode.row_version


@pytest.mark.parametrize("change", ["archive", "discard", "delete_episode", "script"])
def test_storyboard_apply_refuses_invalid_original_scope_without_retargeting(change):
    from short_drama.core.exceptions import BusinessError
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from short_drama.service.generations.admission.business import GenerationBusinessService

    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚展开信纸。")
        generation_id = storyboard_task(session, project, episode)
        if change in {"archive", "discard"}:
            switch_workspace(session, project, archive=change == "archive")
        elif change == "delete_episode":
            episodes = EpisodeService(session)
            page = episodes.list(project.id, project.active_workspace_id)
            episodes.delete(
                project.id,
                project.active_workspace_id,
                episode.id,
                row_version=episode.row_version,
                episodes_version=page.episodes_version,
            )
        else:
            EpisodeService(session).patch(
                project.id,
                project.active_workspace_id,
                episode.id,
                {"row_version": episode.row_version, "script": "后来保存的正文"},
            )
        with pytest.raises(BusinessError):
            GenerationBusinessService(session).apply_storyboard(
                project.id,
                generation_id,
                {"mode": "append", "row_version": episode.row_version, "shots_version": 1},
            )


def test_private_image_draft_edit_does_not_change_accepted_request_or_auto_adoption():
    from copy import deepcopy

    from short_drama.domain import Asset, MediaFile
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from tests.support.workbench_fixtures import new_asset

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="信纸")
        session.add(
            MediaFile(
                id=501,
                scope_user_id=1,
                format_code="image/png",
                storage_locator="minio://images/private.png",
                original_name="private",
            )
        )
        session.commit()
        drafts = UserCreationDraftService(session)
        draft = drafts.save_for_scope(
            project.id,
            project.active_workspace_id,
            "asset_image",
            asset.id,
            {"model_config_id": 1, "input_text": "暖光", "reference_media_ids": [501]},
        )
        task, _ = AIGenerationService(session, settings).create(
            "image",
            saved_image_request(
                AIGenerationService(session, settings),
                {
                    "input": {"prompt": ""},
                    "source": {
                        "scene": "asset_image",
                        "project_id": project.id,
                        "workspace_id": project.active_workspace_id,
                        "asset_id": asset.id,
                        "row_version": asset.row_version,
                        "draft_id": draft.id,
                        "draft_version": draft.draft_version,
                    },
                },
            ),
            "frozen-private-image",
        )
        frozen = deepcopy(session.scalar(select(AIGenerationRecord)).request_data)
        session.commit()
        drafts.save_for_scope(
            project.id,
            project.active_workspace_id,
            "asset_image",
            asset.id,
            {
                "row_version": draft.row_version,
                "input_text": "后来保存的冷光",
                "reference_media_ids": [],
            },
        )
        detail, _storage = finish_image(session, task)
        assert detail["status"] == "succeeded"
        assert session.scalar(select(AIGenerationRecord)).request_data == frozen
        assert frozen["input"]["reference_media_ids"] == ["501"]
        assert "暖光" in frozen["input"]["prompt"]
        assert session.get(Asset, asset.id).media_id is not None


def test_subject_change_keeps_image_history_without_automatic_primary_selection():
    from short_drama.domain import Asset, ImageGroupItem
    from short_drama.service.creation.subjects.subject import SubjectService
    from tests.support.workbench_fixtures import new_asset, new_subject

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        subject = new_subject(session, project, kind="character", name="林晚", summary="年轻旅人")
        asset = new_asset(session, project, kind="character", name="雨衣", subject_id=subject.id)
        task, _ = AIGenerationService(session, settings).create(
            "image",
            saved_image_request(
                AIGenerationService(session, settings),
                {
                    "input": {"prompt": ""},
                    "source": {
                        "scene": "asset_image",
                        "project_id": project.id,
                        "workspace_id": project.active_workspace_id,
                        "asset_id": asset.id,
                        "row_version": asset.row_version,
                    },
                },
            ),
            "subject-image",
        )
        SubjectService(session).patch(
            project.id,
            project.active_workspace_id,
            subject.id,
            {"row_version": subject.row_version, "summary": "年老旅人"},
        )
        detail, _storage = finish_image(session, task)
        assert detail["status"] == "succeeded"
        assert session.scalar(select(ImageGroupItem.media_id)) is not None
        assert session.get(Asset, asset.id).media_id is None


def test_background_storyboard_apply_requires_the_original_project_owner():
    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import AsyncTask
    from short_drama.service.generations.admission.business import GenerationBusinessService

    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚展开信纸。")
        generation_id = storyboard_task(session, project, episode)
        session.info.pop("actor")
        session.get(AsyncTask, generation_id).initiated_by = 99
        session.commit()
        with pytest.raises(WorkflowError) as mismatch:
            GenerationBusinessService(session).apply_storyboard(
                project.id, generation_id, {"mode": "append", "row_version": 1, "shots_version": 1}
            )
        assert mismatch.value.code == "source_mismatch"


def test_legacy_generated_image_history_is_readable_but_cannot_be_adopted():
    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import Asset
    from short_drama.service.media.image_groups.groups import ImageGroupService
    from tests.support.workbench_fixtures import new_asset

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="信纸")
        task, _ = AIGenerationService(session, settings).create(
            "image",
            saved_image_request(
                AIGenerationService(session, settings),
                {
                    "input": {"prompt": "暖光"},
                    "source": {
                        "scene": "asset_image",
                        "project_id": project.id,
                        "workspace_id": project.active_workspace_id,
                        "asset_id": asset.id,
                        "row_version": asset.row_version,
                    },
                },
            ),
            "legacy-image-history",
        )
        finish_image(session, task)
        record = session.scalar(select(AIGenerationRecord))
        source = dict(record.request_data["source"])
        source.pop("workspace_id")
        record.request_data = {**record.request_data, "source": source}
        session.commit()
        groups = ImageGroupService(session)
        history = groups.history_for_scope(
            "asset", project.id, project.active_workspace_id, asset.id
        )
        assert history["total"] == 1
        group = history["items"][0]
        item = group["items"][0]
        with pytest.raises(WorkflowError) as mismatch:
            groups.primary(
                group["id"],
                {
                    "item_id": item["id"],
                    "expected_primary_version": group["primary_version"],
                    "expected_item_version": item["item_version"],
                    "expected_target_version": group["target_version"],
                },
            )
        assert mismatch.value.code == "source_mismatch"
        assert session.get(Asset, asset.id).media_id == int(item["media_id"])


@pytest.mark.parametrize(
    "source",
    [
        {"scene": "asset_image", "asset_id": "120"},
        {"scene": "script_shots", "project_id": "100", "script_id": "110", "content_version": "1"},
        {"scene": "script_assets", "project_id": "100", "script_id": "110"},
    ],
)
def test_retry_rejects_unproven_or_removed_sources_without_changing_raw_history(source):
    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import AsyncTask
    from short_drama.service.base import utcnow

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        source = {**source, "project_id": str(project.id)}
        service = AIGenerationService(session, settings)
        task, _ = service.create(
            "image", saved_image_request(service, {"input": {"prompt": "private"}}), "legacy-retry"
        )
        task_id = int(task["generation_id"])
        raw = session.get(AsyncTask, task_id)
        record = session.scalar(select(AIGenerationRecord))
        raw.status = record.status = "failed"
        raw.finished_at = utcnow()
        record.request_data = {**record.request_data, "source": source}
        session.commit()
        original = record.request_data.copy()
        with pytest.raises(WorkflowError) as refused:
            service.retry(task_id, {}, "refuse-legacy-retry")
        assert refused.value.status_code == 409
        assert refused.value.code == "source_mismatch"
        assert session.get(AIGenerationRecord, record.id).request_data == original
        assert session.scalars(select(AsyncTask)).all() == [raw]
