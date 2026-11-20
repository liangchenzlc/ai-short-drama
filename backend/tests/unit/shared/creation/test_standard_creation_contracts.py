import pytest
from pydantic import ValidationError
from sqlalchemy import select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import Asset, CharacterVoice, ShotAsset, ShotDialogue
from short_drama.schemas.creation.storyboard.management.storyboard import StoryboardCreate
from short_drama.schemas.creation.writing.episodes.episode import EpisodePatch
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.references.asset import ShotAssetService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.support.generation_fixtures import generation_session
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench


def test_title_and_shot_size_survive_versioned_create_update_and_read():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        created = new_shot(session, project, episode, title="Rain", shot_size="wide_shot")
        service = ProjectStoryboardService(session)
        changed = service.update(
            project.id,
            project.active_workspace_id,
            episode.id,
            created.id,
            {"row_version": created.row_version, "title": "Return", "shot_size": None},
        )
        assert (
            service.get(project.id, project.active_workspace_id, episode.id, created.id) == changed
        )
        assert created.title == "Rain" and created.shot_size == "wide_shot"
        assert changed.title == "Return" and changed.shot_size is None
        assert changed.context_hash != created.context_hash and changed.duration_ms == 3000


@pytest.mark.parametrize(
    "fields", [{"title": "x" * 256}, {"title": None}, {"shot_size": "arbitrary_camera_text"}]
)
def test_shot_metadata_rejects_oversize_null_title_and_unknown_size(fields):
    with pytest.raises(ValidationError):
        StoryboardCreate.model_validate({"shots_version": "1", **fields})


def test_plain_text_save_preserves_whitespace_and_checks_version():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        service = EpisodeService(session)
        saved = service.patch(
            project.id,
            project.active_workspace_id,
            episode.id,
            {"row_version": episode.row_version, "script": "body\n\n"},
        )
        unchanged = service.patch(
            project.id,
            project.active_workspace_id,
            episode.id,
            {"row_version": saved.row_version, "script": "body\n\n"},
        )
        assert unchanged.script == "body\n\n" and unchanged.row_version == saved.row_version
        with pytest.raises(WorkflowError) as stale:
            service.patch(
                project.id,
                project.active_workspace_id,
                episode.id,
                {"row_version": episode.row_version, "script": "delayed body"},
            )
        assert stale.value.code == "entity_version_conflict"
        assert service.get(project.id, project.active_workspace_id, episode.id).script == "body\n\n"


def test_script_save_rejects_obsolete_editor_document():
    with pytest.raises(ValidationError):
        EpisodePatch.model_validate(
            {"row_version": "1", "script": "body", "editor_document": {"ops": []}}
        )


def test_scene_type_change_preserves_shot_links_and_requires_current_version():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        asset = new_asset(session, project, kind="scene", name="Station")
        shot = new_shot(session, project, episode)
        ShotAssetService(session).replace(
            project.id,
            project.active_workspace_id,
            episode.id,
            shot.id,
            {"row_version": shot.row_version, "asset_ids": [asset.id]},
        )
        assets = AssetLibraryService(session)
        changed = assets.patch(
            project.id,
            project.active_workspace_id,
            asset.id,
            {"row_version": asset.row_version, "kind": "prop"},
        )
        assert changed.kind == "prop" and changed.row_version == 2 and changed.reference_count == 1
        with session.begin():
            assert (
                session.scalar(select(ShotAsset.id).where(ShotAsset.asset_id == asset.id))
                is not None
            )
        with pytest.raises(WorkflowError) as stale:
            assets.patch(
                project.id,
                project.active_workspace_id,
                asset.id,
                {"row_version": asset.row_version, "kind": "prop"},
            )
        assert stale.value.code == "asset_version_conflict"


def test_prop_can_become_character_but_character_history_cannot_be_discarded():
    with generation_session() as session:
        project = new_workbench(session)
        asset = new_asset(session, project, kind="prop", name="Puppet")
        assets = AssetLibraryService(session)
        changed = assets.patch(
            project.id,
            project.active_workspace_id,
            asset.id,
            {"row_version": asset.row_version, "kind": "character"},
        )
        with session.begin():
            pointer = session.get(Asset, asset.id).current_version_id
            assert pointer is not None
        with pytest.raises(WorkflowError) as history:
            assets.patch(
                project.id,
                project.active_workspace_id,
                asset.id,
                {"row_version": changed.row_version, "kind": "scene"},
            )
        assert history.value.code == "asset_kind_incompatible"
        with session.begin():
            assert session.get(Asset, asset.id).current_version_id == pointer
        session.info["actor"] = actor(2)
        with pytest.raises(NotFound):
            assets.patch(
                project.id,
                project.active_workspace_id,
                asset.id,
                {"row_version": changed.row_version, "kind": "prop"},
            )


@pytest.mark.parametrize("dependency", ["voice", "dialogue"])
def test_character_voice_and_dialogue_dependencies_block_type_change(dependency):
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        shot = new_shot(session, project, episode)
        owner = session.info.pop("actor")
        with session.begin():
            asset = Asset(
                id=99,
                project_id=project.id,
                workspace_id=project.active_workspace_id,
                position=1,
                kind="character",
                name="Imported character",
            )
            session.add(asset)
            session.flush()
            if dependency == "voice":
                session.add(
                    CharacterVoice(
                        project_id=project.id,
                        asset_id=asset.id,
                        row_version=1,
                        record_id=1,
                        media_id=1,
                    )
                )
            else:
                session.add(
                    ShotDialogue(
                        shot_id=shot.id,
                        row_version=1,
                        document={"lines": [{"character_id": str(asset.id), "text": "Return"}]},
                    )
                )
        session.info["actor"] = owner
        with pytest.raises(WorkflowError) as reference:
            AssetLibraryService(session).patch(
                project.id,
                project.active_workspace_id,
                asset.id,
                {"row_version": 1, "kind": "prop"},
            )
        assert reference.value.code == "asset_kind_incompatible"
        with session.begin():
            assert session.get(Asset, asset.id).kind == "character"
            assert (
                session.scalar(select(CharacterVoice if dependency == "voice" else ShotDialogue))
                is not None
            )
