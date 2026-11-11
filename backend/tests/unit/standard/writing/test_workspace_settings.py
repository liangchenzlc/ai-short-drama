import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import Project, ProjectWorkspace, StoryDocument, WorkspaceSettings
from short_drama.schemas.creation.writing.settings.settings import (
    WorkspaceSettingsSave,
    WorkspaceSettingsValues,
)
from short_drama.schemas.creation.writing.story.document import StoryDocumentPatch
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService
from tests.support.generation_fixtures import generation_session
from tests.support.integration.identity import actor, session_factory
from tests.support.workbench_fixtures import new_workbench


def settings_payload(read, **changes):
    values = {key: getattr(read, key) for key in WorkspaceSettingsValues.model_fields}
    return WorkspaceSettingsSave(**(values | {"row_version": read.row_version} | changes))


def test_loaded_source_is_independent_and_no_change_keeps_versions_and_audit():
    with generation_session() as session:
        project = new_workbench(session)
        settings = WorkspaceSettingsService(session)
        old = settings.get(project.id, project.active_workspace_id)
        saved = settings.save(
            project.id,
            project.active_workspace_id,
            settings_payload(
                old,
                source_text="这是载入材料",
                format="series",
                planned_episode_count=24,
                target_episode_duration_seconds=90,
            ),
        )
        story = StoryDocumentService(session).get(project.id, project.active_workspace_id)
        assert saved.source_text == "这是载入材料" and story.global_outline == ""
        assert saved.row_version == old.row_version + 1
        unchanged = settings.save(project.id, project.active_workspace_id, settings_payload(saved))
        assert unchanged == saved
        with session.begin():
            assert session.get(Project, project.id).row_version == project.row_version
            assert (
                session.get(Project, project.id).active_workspace_id == project.active_workspace_id
            )
            assert session.get(ProjectWorkspace, project.active_workspace_id).episodes_version == 1


def test_new_session_reads_saved_empty_text_and_cleared_choices():
    with generation_session() as session:
        project = new_workbench(session)
        settings = WorkspaceSettingsService(session)
        read = settings.get(project.id, project.active_workspace_id)
        saved = settings.save(
            project.id,
            project.active_workspace_id,
            settings_payload(read, visual_style="", audience_gender=None, audience_age=None),
        )
        StoryDocumentService(session).patch(
            project.id,
            project.active_workspace_id,
            StoryDocumentPatch(row_version=1, logline="一句话", world_background=" \r\n世界  "),
        )
        with session_factory(session.get_bind())() as other:
            assert (
                WorkspaceSettingsService(other).get(project.id, project.active_workspace_id)
                == saved
            )
            story = StoryDocumentService(other).get(project.id, project.active_workspace_id)
            assert story.logline == "一句话" and story.world_background == " \r\n世界  "
            assert story.synopsis == story.global_outline == ""


def test_story_patch_only_changes_present_fields_and_no_change_keeps_audit():
    with generation_session() as session:
        project = new_workbench(session)
        service = StoryDocumentService(session)
        first = service.patch(
            project.id,
            project.active_workspace_id,
            {"row_version": 1, "synopsis": "梗概", "global_outline": "初稿"},
        )
        second = service.patch(
            project.id,
            project.active_workspace_id,
            {"row_version": first.row_version, "global_outline": "终稿"},
        )
        assert second.synopsis == "梗概" and second.global_outline == "终稿"
        assert second.row_version == 3
        assert service.patch(project.id, project.active_workspace_id, {"row_version": 3}) == second
        assert (
            service.patch(
                project.id, project.active_workspace_id, {"row_version": 3, "synopsis": "梗概"}
            )
            == second
        )
        with pytest.raises(WorkflowError) as conflict:
            service.patch(
                project.id, project.active_workspace_id, {"row_version": 2, "logline": "旧稿"}
            )
        assert conflict.value.status_code == 409
        assert conflict.value.code == "entity_version_conflict"
        with pytest.raises(WorkflowError) as unchanged_conflict:
            service.patch(
                project.id,
                project.active_workspace_id,
                {"row_version": 2, "global_outline": "终稿"},
            )
        assert unchanged_conflict.value.status_code == 409
        assert unchanged_conflict.value.code == "entity_version_conflict"
        assert service.get(project.id, project.active_workspace_id) == second


def test_settings_stale_version_rejects_even_when_content_is_unchanged():
    with generation_session() as session:
        project = new_workbench(session)
        service = WorkspaceSettingsService(session)
        old = service.get(project.id, project.active_workspace_id)
        current = service.save(
            project.id, project.active_workspace_id, settings_payload(old, genre="悬疑")
        )
        with pytest.raises(WorkflowError) as conflict:
            service.save(
                project.id, project.active_workspace_id, settings_payload(current, row_version=1)
            )
        assert conflict.value.status_code == 409
        assert conflict.value.code == "entity_version_conflict"
        assert service.get(project.id, project.active_workspace_id) == current


@pytest.mark.parametrize("model", [WorkspaceSettings, StoryDocument])
def test_get_does_not_recreate_a_missing_document(model):
    with generation_session() as session:
        project = new_workbench(session)
        service = (
            WorkspaceSettingsService(session)
            if model is WorkspaceSettings
            else StoryDocumentService(session)
        )
        with session.begin():
            session.delete(session.get(model, project.active_workspace_id))
        with pytest.raises(NotFound):
            service.get(project.id, project.active_workspace_id)
        with session.begin():
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_documents_hide_wrong_project_owner_and_deleted_workspace():
    with generation_session() as session:
        first, second = new_workbench(session), new_workbench(session)
        for service in (WorkspaceSettingsService(session), StoryDocumentService(session)):
            with pytest.raises(NotFound):
                service.get(first.id, second.active_workspace_id)
            session.info["actor"] = actor(2)
            with pytest.raises(NotFound):
                service.get(first.id, first.active_workspace_id)
            session.info["actor"] = actor()
        with session.begin():
            session.get(ProjectWorkspace, first.active_workspace_id).deleted_at = first.created_at
        for service in (WorkspaceSettingsService(session), StoryDocumentService(session)):
            with pytest.raises(NotFound):
                service.get(first.id, first.active_workspace_id)


def test_save_revalidates_tampered_dto_before_entering_a_transaction():
    with generation_session() as session:
        project = new_workbench(session)
        settings = WorkspaceSettingsService(session)
        old = settings.get(project.id, project.active_workspace_id)
        tampered = settings_payload(old).model_copy(
            update={"target_episode_duration_seconds": True}
        )
        with pytest.raises(ValidationError):
            settings.save(project.id, project.active_workspace_id, tampered)
        assert settings.get(project.id, project.active_workspace_id) == old
        story = StoryDocumentService(session)
        invalid = StoryDocumentPatch(row_version=1).model_copy(update={"synopsis": None})
        with pytest.raises(ValidationError):
            story.patch(project.id, project.active_workspace_id, invalid)
        assert story.get(project.id, project.active_workspace_id).row_version == 1
