from copy import deepcopy

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import (
    AIGenerationRecord,
    Asset,
    AssetVersion,
    AsyncTask,
    MediaFile,
    Project,
    ProjectWorkspace,
    ShotImage,
    UserCreationDraft,
)
from short_drama.schemas.creation.assets.management.assets import AssetCreate, AssetPatch
from short_drama.schemas.creation.storyboard.management.storyboard import (
    StoryboardCreate,
    StoryboardUpdate,
)
from short_drama.service.base import utcnow
from short_drama.service.creation.assets.management.version import AssetVersionService
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.videos.video_context import video_source_changed
from short_drama.service.generations.admission.context import GenerationContextService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.utils.snowflake import next_id
from tests.support.generation_fixtures import config, generation_session, settings
from tests.support.workbench_fixtures import (
    new_asset,
    new_episode,
    new_shot,
    new_workbench,
    saved_image_request,
)


def next_workspace(session, project, *, discard=False):
    # Lifecycle switching is Task12; this fixture only establishes stored lifecycle facts.
    with session.begin():
        original = session.get(ProjectWorkspace, project.active_workspace_id)
        setattr(original, "deleted_at" if discard else "archived_at", utcnow())
        workspace = ProjectWorkspace(
            id=next_id(),
            project_id=project.id,
            sequence=original.sequence + 1,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(workspace)
        session.flush()
        session.get(Project, project.id).active_workspace_id = workspace.id
    return project.model_copy(update={"active_workspace_id": workspace.id})


def save(session, project, purpose, obj, **values):
    return UserCreationDraftService(session).save_for_scope(
        project.id, project.active_workspace_id, purpose, obj.id, values
    )


def get(session, project, purpose, obj):
    return UserCreationDraftService(session).get_for_scope(
        project.id, project.active_workspace_id, purpose, obj.id
    )


def test_video_draft_rejects_reference_asset_from_another_workspace():
    with generation_session() as session:
        first = new_workbench(session)
        asset = new_asset(session, first, kind="prop", name="umbrella")
        second = next_workspace(session, first)
        episode = new_episode(session, second)
        shot = new_shot(session, second, episode)
        with pytest.raises(NotFound):
            save(
                session,
                second,
                "storyboard_video",
                shot,
                video_references=[{"type": "asset", "asset_id": asset.id}],
            )


def test_model_free_save_survives_service_restart_without_work_or_generation_writes():
    with generation_session() as session:
        project = new_workbench(session)
        asset = new_asset(session, project, kind="character", name="raincoat")
        before = asset.model_dump(exclude={"position", "generation_settings"})
        with session.begin():
            version = session.get(AssetVersion, asset.current_version_id)
            snapshot = deepcopy(version.snapshot_json)
        draft = save(
            session,
            project,
            "asset_image",
            asset,
            model_config_id=None,
            input_text="rain on the umbrella",
        )
        session.expire_all()
        loaded = get(session, project, "asset_image", asset)
        assert loaded.input_text == draft.input_text and loaded.model_config_id is None
        assert loaded.workspace_id == project.active_workspace_id
        from short_drama.service.creation.assets.management.library import AssetLibraryService

        artwork = AssetLibraryService(session).get(
            project.id, project.active_workspace_id, asset.id
        )
        assert artwork.model_dump(exclude={"generation_settings"}) == before
        assert artwork.generation_settings.prompt_summary == loaded.input_text
        assert artwork.generation_settings.settings_version == loaded.draft_version
        with session.begin():
            assert session.get(AssetVersion, asset.current_version_id).snapshot_json == snapshot
            assert (
                AssetVersionService(session).current_snapshot_locked(session.get(Asset, asset.id))
                == snapshot
            )
            for model in (AsyncTask, AIGenerationRecord):
                assert session.scalar(select(func.count()).select_from(model)) == 0
            assert session.scalar(select(func.count()).select_from(AssetVersion)) == 1


def test_put_requires_current_row_version_and_advances_draft_version_only_for_content_or_source():
    with generation_session() as session:
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        assert get(session, project, "asset_image", asset) is None
        with pytest.raises(WorkflowError) as missing:
            save(session, project, "asset_image", asset, row_version=1)
        assert missing.value.code == "draft_version_conflict"
        first = save(session, project, "asset_image", asset, input_text="base")
        for values in ({}, {"row_version": first.row_version + 1}):
            with pytest.raises(WorkflowError) as conflict:
                save(session, project, "asset_image", asset, **values)
            assert conflict.value.code == "draft_version_conflict"
        same = save(
            session, project, "asset_image", asset, row_version=first.row_version, input_text="base"
        )
        assert same.row_version == 2 and same.draft_version == 1
        changed = save(session, project, "asset_image", asset, row_version=2, input_text="new")
        assert changed.row_version == changed.draft_version + 1 == 3
        from short_drama.service.creation.assets.management.library import AssetLibraryService

        AssetLibraryService(session).patch(
            project.id,
            project.active_workspace_id,
            asset.id,
            {"row_version": asset.row_version, "name": "red umbrella"},
        )
        refreshed = save(session, project, "asset_image", asset, row_version=3)
        assert (
            refreshed.row_version == 4
            and refreshed.draft_version == 3
            and refreshed.source_version == 2
        )
        with pytest.raises(WorkflowError):
            save(session, project, "asset_image", asset, row_version=3, input_text="delayed")
        assert get(session, project, "asset_image", asset).input_text == "new"


@pytest.mark.parametrize("purpose", ["asset_image", "storyboard_image"])
@pytest.mark.parametrize("existing", [False, True], ids=["create", "update"])
def test_image_draft_save_rejects_overlong_input_without_persisting_changes(purpose, existing):
    with generation_session() as session:
        project = new_workbench(session)
        obj = (
            new_asset(session, project, kind="prop", name="umbrella")
            if purpose == "asset_image"
            else new_shot(session, project, new_episode(session, project))
        )
        before = save(session, project, purpose, obj, input_text="original") if existing else None
        versions = {"row_version": before.row_version} if before else {}
        for length in (4001, 16000):
            with pytest.raises(WorkflowError) as rejected:
                save(session, project, purpose, obj, input_text="x" * length, **versions)
            assert rejected.value.status_code == 422
            assert rejected.value.code == "invalid_creation_draft"
            loaded = get(session, project, purpose, obj)
            if before:
                assert loaded.model_dump() == before.model_dump()
            else:
                assert loaded is None
                with session.begin():
                    assert session.scalar(select(func.count()).select_from(UserCreationDraft)) == 0
        saved = save(session, project, purpose, obj, input_text="x" * 4000, **versions)
        assert saved.input_text == "x" * 4000
        assert (saved.row_version, saved.draft_version) == ((2, 2) if existing else (1, 1))


def test_purpose_workspace_and_object_membership_are_independent():
    with generation_session() as session:
        first = new_workbench(session)
        episode = new_episode(session, first)
        shot = new_shot(session, first, episode)
        image = save(session, first, "storyboard_image", shot, input_text="image")
        video = save(session, first, "storyboard_video", shot, input_text="video")
        assert image.id != video.id
        second = next_workspace(session, first)
        for method, args in (
            ("get_for_scope", (first.id, second.active_workspace_id, "storyboard_image", shot.id)),
            (
                "save_for_scope",
                (first.id, second.active_workspace_id, "storyboard_image", shot.id, {}),
            ),
            ("get_for_scope", (first.id, first.active_workspace_id, "asset_image", shot.id)),
        ):
            with pytest.raises(NotFound):
                getattr(UserCreationDraftService(session), method)(*args)
        assert get(session, first, "storyboard_image", shot).input_text == "image"
        with pytest.raises(WorkflowError) as archived:
            save(session, first, "storyboard_image", shot, row_version=image.row_version)
        assert archived.value.code == "workspace_archived"
        next_workspace(session, second, discard=True)
        with pytest.raises(NotFound):
            UserCreationDraftService(session).get_for_scope(
                first.id, second.active_workspace_id, "storyboard_image", shot.id
            )


def test_discarded_workspace_hides_its_private_draft():
    with generation_session() as session:
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        draft = save(session, project, "asset_image", asset)
        next_workspace(session, project, discard=True)
        for method, args in (
            ("get_for_scope", (project.id, project.active_workspace_id, "asset_image", asset.id)),
            (
                "save_for_scope",
                (
                    project.id,
                    project.active_workspace_id,
                    "asset_image",
                    asset.id,
                    {"row_version": draft.row_version},
                ),
            ),
        ):
            with pytest.raises(NotFound):
                getattr(UserCreationDraftService(session), method)(*args)
        with session.begin():
            assert (
                session.scalar(select(UserCreationDraft).where(UserCreationDraft.id == draft.id))
                is None
            )


def test_personal_reference_media_remains_allowed_and_urls_are_not_persisted():
    with generation_session() as session:
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        with session.begin():
            session.add(
                MediaFile(
                    id=501,
                    scope_user_id=1,
                    project_id=None,
                    format_code="image/png",
                    storage_locator="minio://private/ref.png",
                    original_name="",
                )
            )
        draft = save(session, project, "asset_image", asset, reference_media_ids=["501", "501"])
        assert draft.reference_media_ids == [501]
        assert draft.reference_images[0].url is None
        with session.begin():
            stored = session.get(UserCreationDraft, draft.id)
            assert stored.reference_media_ids == ["501"]
            assert "url" not in stored.__dict__


@pytest.mark.parametrize(
    "purpose,settings",
    [
        ("asset_image", {"video_settings": {"resolution": "720p"}}),
        ("storyboard_video", {"image_settings": {"count": 1}}),
    ],
)
def test_wrong_purpose_settings_are_rejected(purpose, settings):
    with generation_session() as session:
        project = new_workbench(session)
        asset = (
            new_asset(session, project, kind="prop", name="umbrella")
            if purpose == "asset_image"
            else new_shot(session, project, new_episode(session, project))
        )
        with pytest.raises(WorkflowError) as invalid:
            save(session, project, purpose, asset, **settings)
        assert invalid.value.code == "invalid_creation_draft"


def test_shared_asset_and_shot_contracts_reject_private_input_fields():
    for field, value in {"prompt": "private", "model_id": 1, "reference_media_ids": []}.items():
        with pytest.raises(ValidationError):
            AssetCreate.model_validate({"kind": "prop", "name": "umbrella", field: value})
        with pytest.raises(ValidationError):
            AssetPatch.model_validate({"row_version": 1, field: value})
    for field, value in {
        "image_settings": {"resolution": "2K"},
        "video_prompt": "private",
        "video_settings": {},
        "reference_media_ids": [],
    }.items():
        with pytest.raises(ValidationError):
            StoryboardCreate.model_validate({"shots_version": 1, field: value})
        with pytest.raises(ValidationError):
            StoryboardUpdate.model_validate({"row_version": 1, field: value})


def test_image_freeze_uses_only_saved_private_input_and_keeps_original_snapshot():
    with generation_session() as session:
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        model = config(session)
        draft = save(
            session,
            project,
            "asset_image",
            asset,
            model_config_id=model.id,
            input_text="old input",
            image_settings={"resolution": "4K", "count": 2},
        )
        body = {
            "source": {
                "scene": "asset_image",
                "project_id": str(project.id),
                "workspace_id": str(project.active_workspace_id),
                "asset_id": str(asset.id),
                "row_version": str(asset.row_version),
                "draft_id": str(draft.id),
                "draft_version": str(draft.draft_version),
            },
            "parameters": {},
            "input": {"prompt": "unsaved"},
        }
        with session.begin():
            frozen = UserCreationDraftService(session).freeze_for_generation(body)
            prepared = GenerationContextService(session).prepare_asset_image(frozen)
        snapshot = deepcopy(prepared)
        save(
            session,
            project,
            "asset_image",
            asset,
            row_version=draft.row_version,
            input_text="new input",
        )
        assert prepared == snapshot
        assert (
            "old input" in prepared["input"]["prompt"]
            and "unsaved" not in prepared["input"]["prompt"]
        )
        assert prepared["parameters"]["resolution"] == "4K"
        assert prepared["source_snapshot"]["creation_draft"]["workspace_id"] == str(
            project.active_workspace_id
        )


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_null_saved_image_settings_do_not_retain_inline_parameters(kind):
    with generation_session() as session:
        model = config(session)
        model.provider, model.model_key = "ark", "doubao-seedream-4-5"
        session.commit()
        project = new_workbench(session)
        target = (
            new_asset(session, project, kind="prop", name="umbrella")
            if kind == "asset"
            else new_shot(session, project, new_episode(session, project), script="umbrella")
        )
        draft = save(
            session,
            project,
            "asset_image" if kind == "asset" else "storyboard_image",
            target,
            model_config_id=model.id,
            input_text="rain on the umbrella",
            image_settings=None,
        )
        source = {
            "scene": f"{kind}_image",
            "project_id": project.id,
            "workspace_id": target.workspace_id,
            f"{kind}_id": target.id,
            "row_version": target.row_version,
            "draft_id": draft.id,
            "draft_version": draft.draft_version,
        }
        if kind == "shot":
            with session.begin():
                context_hash = GenerationContextService(session).locked_shot_context(target.id)[4]
            source.update(
                episode_id=target.episode_id,
                context_mode="saved",
                context_hash=context_hash,
                layout="single",
            )
        receipt, created = AIGenerationService(session, settings).create(
            "image",
            {
                "input": {"prompt": "unsaved"},
                "parameters": {"count": 2, "aspect": "16:9", "resolution": "2K"},
                "source": source,
            },
            f"null-settings-{kind}",
        )
        assert created and receipt["status"] == "queued"
        with session.begin():
            request = session.scalar(select(AIGenerationRecord)).request_data
            assert request["parameters"] == {"count": 1, "aspect": None, "resolution": None}
            assert request["source_snapshot"]["creation_draft"]["image_settings"] is None
            assert "unsaved" not in request["input"]["prompt"]


def test_video_freeze_uses_private_inputs_without_draft_changes_staling_adopted_source():
    with generation_session() as session:
        project = new_workbench(session)
        shot = new_shot(session, project, new_episode(session, project), script="a person walks")
        model = config(session, "video")
        draft = save(
            session,
            project,
            "storyboard_video",
            shot,
            model_config_id=model.id,
            input_text="slow camera",
            video_settings={"resolution": "1080p"},
            video_references=[],
        )
        body = {
            "source": {
                "scene": "shot_video",
                "project_id": str(project.id),
                "workspace_id": str(project.active_workspace_id),
                "episode_id": str(shot.episode_id),
                "shot_id": str(shot.id),
                "row_version": str(shot.row_version),
                "context_hash": shot.video_context_hash,
                "reference_media_id": None,
                "draft_id": str(draft.id),
                "draft_version": str(draft.draft_version),
            },
            "parameters": {},
        }
        with session.begin():
            frozen = UserCreationDraftService(session).freeze_for_generation(body)
            prepared = GenerationContextService(session).prepare_shot_video(frozen)
            _, obj, _, _, shot_hash = GenerationContextService(session).locked_shot_context(shot.id)
            assert not video_source_changed(
                session, prepared["source_snapshot"], shot_hash, obj, None, project.id
            )
        save(
            session,
            project,
            "storyboard_video",
            shot,
            row_version=draft.row_version,
            input_text="new private prompt",
            video_settings={"resolution": "480p"},
        )
        with session.begin():
            _, obj, _, _, shot_hash = GenerationContextService(session).locked_shot_context(shot.id)
            assert not video_source_changed(
                session, prepared["source_snapshot"], shot_hash, obj, None, project.id
            )
        assert "slow camera" in prepared["input"]["prompt"]
        assert prepared["parameters"]["resolution"] == "1080p"
        assert (
            ProjectStoryboardService(session)
            .get(project.id, project.active_workspace_id, shot.episode_id, shot.id)
            .row_version
            == shot.row_version
        )


def test_video_selected_references_are_frozen_but_actual_asset_media_changes_are_detected():
    from short_drama.service.creation.assets.management.assets import AssetService

    with generation_session() as session:
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        shot = new_shot(session, project, new_episode(session, project))
        model = config(session, "video")
        with session.begin():
            for identifier in (501, 502):
                session.add(
                    MediaFile(
                        id=identifier,
                        project_id=project.id,
                        format_code="image/png",
                        storage_locator=f"minio://images/{identifier}.png",
                        original_name="",
                    )
                )
        AssetService(session).update(asset.id, {"row_version": 1, "media_id": 501})
        draft = save(
            session,
            project,
            "storyboard_video",
            shot,
            model_config_id=model.id,
            input_text="slow camera",
            video_references=[{"type": "asset", "asset_id": asset.id}],
        )
        body = {
            "source": {
                "scene": "shot_video",
                "project_id": str(project.id),
                "workspace_id": str(project.active_workspace_id),
                "episode_id": str(shot.episode_id),
                "shot_id": str(shot.id),
                "row_version": str(shot.row_version),
                "context_hash": shot.video_context_hash,
                "reference_media_id": None,
                "draft_id": str(draft.id),
                "draft_version": str(draft.draft_version),
            },
            "parameters": {},
        }
        with session.begin():
            prepared = GenerationContextService(session).prepare_shot_video(
                UserCreationDraftService(session).freeze_for_generation(body)
            )
        frozen = deepcopy(prepared)
        save(
            session,
            project,
            "storyboard_video",
            shot,
            row_version=draft.row_version,
            video_references=[],
        )
        with session.begin():
            _, obj, _, _, shot_hash = GenerationContextService(session).locked_shot_context(shot.id)
            assert not video_source_changed(
                session, prepared["source_snapshot"], shot_hash, obj, None, project.id
            )
        AssetService(session).update(asset.id, {"row_version": 2, "media_id": 502})
        with session.begin():
            _, obj, _, _, shot_hash = GenerationContextService(session).locked_shot_context(shot.id)
            assert video_source_changed(
                session, prepared["source_snapshot"], shot_hash, obj, None, project.id
            )
        assert prepared == frozen
        assert prepared["input"]["reference_media_ids"] == ["501"]


def test_video_draft_accepts_own_shot_image_and_rejects_foreign_shot_image():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        own, other = new_shot(session, project, episode), new_shot(session, project, episode)
        with session.begin():
            for identifier, target in ((501, own), (502, other)):
                session.add(
                    MediaFile(
                        id=identifier,
                        scope_user_id=None,
                        project_id=project.id,
                        format_code="image/png",
                        storage_locator=f"minio://images/{identifier}.png",
                        original_name="",
                    )
                )
                session.flush()
                session.add(
                    ShotImage(
                        id=next_id(),
                        project_id=project.id,
                        shot_id=target.id,
                        media_id=identifier,
                        prompt="old frozen prompt",
                        layout="single",
                        resolution="2K",
                    )
                )
        saved = save(
            session,
            project,
            "storyboard_video",
            own,
            video_references=[{"type": "shot_image", "media_id": 501}],
        )
        assert saved.video_references[0].media_id == 501
        with pytest.raises(NotFound):
            save(
                session,
                project,
                "storyboard_video",
                own,
                row_version=saved.row_version,
                video_references=[{"type": "shot_image", "media_id": 502}],
            )


def test_draft_save_preserves_historical_prompt_and_reference_json_in_current_artwork():
    from short_drama.service.creation.assets.management.version import canonical_current

    with generation_session() as session:
        project = new_workbench(session)
        item = new_asset(session, project, kind="character", name="raincoat")
        with session.begin():
            session.add(
                MediaFile(
                    id=501,
                    project_id=project.id,
                    format_code="image/png",
                    storage_locator="minio://image/historical.png",
                    original_name="",
                )
            )
            session.flush()
            asset = session.get(Asset, item.id)
            snapshot = canonical_current(asset)
            snapshot["asset"]["prompt"] = "historic prompt"
            snapshot["definition"] = {"prompt": "historic definition"}
            snapshot["generation_reference_ids"] = ["501"]
            current = AssetVersionService(session).append_locked(asset, snapshot=snapshot)
            frozen = deepcopy(current.snapshot_json)
        save(
            session,
            project,
            "asset_image",
            item,
            input_text="new private input",
            reference_media_ids=[],
        )
        with session.begin():
            asset = session.get(Asset, item.id)
            assert AssetVersionService(session).current_snapshot_locked(asset) == frozen
            assert frozen["asset"]["prompt"] == "historic prompt"
            assert frozen["generation_reference_ids"] == ["501"]


def test_admission_freezes_draft_prompt_and_replays_original_request_after_later_save():
    with generation_session() as session:
        model = config(session)
        model.base_url = "https://api.openai.com"
        model.model_key = "gpt-image-1"
        session.commit()
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        draft = save(
            session,
            project,
            "asset_image",
            asset,
            model_config_id=model.id,
            input_text="rain on the umbrella",
            image_settings={"layout": "single"},
        )
        payload = {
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
        }
        service = AIGenerationService(session, settings)
        receipt, created = service.create(
            "image", saved_image_request(service, payload), "frozen-private-input"
        )
        assert created and receipt["status"] == "queued"
        with session.begin():
            record = session.scalar(select(AIGenerationRecord))
            original = deepcopy(record.request_data)
            assert original["input"]["prompt"].startswith("rain on the umbrella\n")
            assert "umbrella" in original["input"]["prompt"]
            assert original["source_snapshot"]["instructions"] == draft.input_text
            assert original["creation_draft_snapshot"]["workspace_id"] == str(
                project.active_workspace_id
            )
            assert "layout" not in original["parameters"]
        save(
            session,
            project,
            "asset_image",
            asset,
            row_version=draft.row_version,
            input_text="later private input",
        )
        replay, created = service.create(
            "image", saved_image_request(service, payload), "frozen-private-input"
        )
        assert not created and replay["generation_id"] == receipt["generation_id"]
        with pytest.raises(WorkflowError) as conflict:
            service.create(
                "image", saved_image_request(service, payload), "new-request-with-old-draft-version"
            )
        assert conflict.value.code == "draft_version_conflict"
        with session.begin():
            record = session.scalar(select(AIGenerationRecord))
            assert record.request_data == original
            assert session.scalar(select(func.count()).select_from(AsyncTask)) == 1
