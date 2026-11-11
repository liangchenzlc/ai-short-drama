import pytest
from sqlalchemy import func, select, update

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import AIModelConfig, Project, ProjectScript, ShotScript
from short_drama.service.projects.management.project import ProjectService
from tests.support.generation_fixtures import generation_session
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_workbench


def test_standard_project_has_current_workspace_and_empty_documents():
    with generation_session() as session:
        project = new_workbench(session)
        assert project.model_dump().get("active_workspace_id") is not None
        from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings
        from short_drama.service.creation.workspaces.access import require_workspace

        with session.begin():
            workspace = require_workspace(session, project.id, project.active_workspace_id)
            assert workspace.sequence == workspace.episodes_version == 1
            assert workspace.archived_at is None and workspace.deleted_at is None
            settings = session.get(WorkspaceSettings, workspace.id)
            story = session.get(StoryDocument, workspace.id)
            assert settings.row_version == story.row_version == 1
            assert (settings.origin, settings.source_text, settings.format) == (None, "", "single")
            assert (settings.visual_style, settings.audience_gender, settings.audience_age) == (
                "写实电影",
                "all",
                "young",
            )
            assert (
                story.logline,
                story.synopsis,
                story.world_background,
                story.global_outline,
            ) == ("", "", "", "")
            assert settings.created_by == settings.updated_by == 1
            assert story.created_by == story.updated_by == workspace.created_by == 1
            for model in (AIModelConfig, ProjectScript, ShotScript):
                assert session.scalar(select(func.count()).select_from(model)) == 0
            assert session.scalar(select(func.count()).select_from(ProjectWorkspace)) == 1
        assert project.model_dump(mode="json")["active_workspace_id"] == str(workspace.id)


def test_canvas_creation_keeps_idempotency_and_has_no_workbench():
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    with generation_session() as session:
        service = ProjectService(session)
        payload = {"name": "画布", "workspace_mode": "infinite_canvas"}
        first = service.create_project(payload, idempotency_key="canvas-without-workbench")
        replay = service.create_project(payload, idempotency_key="canvas-without-workbench")
        assert first.id == replay.id and first.primary_canvas_id == replay.primary_canvas_id
        assert first.active_workspace_id is None
        with session.begin():
            for model in (ProjectWorkspace, WorkspaceSettings, StoryDocument):
                assert session.scalar(select(func.count()).select_from(model)) == 0


def test_initial_document_failure_rolls_back_project_and_workspace(monkeypatch):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    def fail_document(*args, **kwargs):
        raise RuntimeError("document initialization failed")

    monkeypatch.setattr(WorkspaceDAO, "create_story_document", fail_document)
    with generation_session() as session:
        with pytest.raises(RuntimeError, match="document initialization failed"):
            new_workbench(session)
        with session.begin():
            for model in (Project, ProjectWorkspace, WorkspaceSettings, StoryDocument):
                assert session.scalar(select(func.count()).select_from(model)) == 0


def test_workspace_access_checks_owner_nesting_deletion_then_writability():
    from short_drama.domain import ProjectWorkspace, StoryDocument
    from short_drama.service.base import utcnow
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        first, second = new_workbench(session), new_workbench(session)
        with session.begin():
            stale_story = session.get(StoryDocument, first.active_workspace_id)
        trusted_actor = session.info.pop("actor")
        with session.begin():
            workspace = session.get(ProjectWorkspace, first.active_workspace_id)
            workspace.archived_at = utcnow()
        session.info["actor"] = trusted_actor
        with session.begin():
            assert require_workspace(session, first.id, first.active_workspace_id).archived_at
            assert (
                session.scalar(
                    select(StoryDocument).where(
                        StoryDocument.workspace_id == first.active_workspace_id
                    )
                )
                is not None
            )
            with pytest.raises(NotFound):
                require_workspace(session, second.id, first.active_workspace_id, writable=True)
            with pytest.raises(WorkflowError) as archived:
                require_workspace(session, first.id, first.active_workspace_id, writable=True)
            assert archived.value.code == "workspace_archived" and archived.value.status_code == 409
        with pytest.raises(WorkflowError) as archived:
            with session.begin():
                stale_story.synopsis = "identity-map write"
                session.flush()
        assert archived.value.code == "workspace_archived"
        with pytest.raises(WorkflowError) as bulk:
            with session.begin():
                session.execute(update(StoryDocument).values(synopsis="bulk write"))
        assert bulk.value.code == "guarded_workspace_bulk_write"
        session.info["actor"] = actor(2)
        with session.begin(), pytest.raises(NotFound):
            require_workspace(session, first.id, first.active_workspace_id, writable=True)
        session.info.pop("actor")
        with session.begin():
            workspace = session.get(ProjectWorkspace, first.active_workspace_id)
            workspace.archived_at, workspace.deleted_at = None, utcnow()
        session.info["actor"] = trusted_actor
        with session.begin():
            assert (
                session.scalar(
                    select(StoryDocument).where(
                        StoryDocument.workspace_id == first.active_workspace_id
                    )
                )
                is None
            )
            assert (
                session.scalar(
                    select(ProjectWorkspace).where(ProjectWorkspace.id == first.active_workspace_id)
                )
                is None
            )
            for writable in (False, True):
                with pytest.raises(NotFound):
                    require_workspace(
                        session, first.id, first.active_workspace_id, writable=writable
                    )


@pytest.mark.parametrize("with_actor", [False, True])
def test_orphan_workspace_cannot_be_accessed_by_internal_or_actor_calls(with_actor):
    from short_drama.domain import ProjectWorkspace, StoryDocument
    from short_drama.service.base import utcnow
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        saved_actor = session.info.pop("actor")
        with session.begin():
            session.add(
                ProjectWorkspace(
                    id=9001,
                    project_id=9000,
                    sequence=1,
                    episodes_version=1,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            session.add(
                StoryDocument(
                    workspace_id=9001,
                    logline="",
                    synopsis="",
                    world_background="",
                    global_outline="",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
        if with_actor:
            session.info["actor"] = saved_actor
        with session.begin():
            with pytest.raises(NotFound):
                require_workspace(session, 9000, 9001)
            if with_actor:
                assert session.scalar(select(StoryDocument)) is None


def test_deleted_project_hides_workspace_and_keeps_pointer():
    from short_drama.domain import ProjectWorkspace, StoryDocument
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        project = new_workbench(session)
        ProjectService(session).delete_project(project.id, project.row_version)
        with session.begin():
            with pytest.raises(NotFound):
                require_workspace(session, project.id, project.active_workspace_id)
            assert session.scalar(select(ProjectWorkspace)) is None
            assert session.scalar(select(StoryDocument)) is None
        session.info.pop("actor")
        with session.begin():
            assert (
                session.get(Project, project.id).active_workspace_id == project.active_workspace_id
            )


def test_writability_uses_current_pointer_even_without_archive_timestamps():
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.base import utcnow
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        project = new_workbench(session)
        with session.begin():
            session.add(
                ProjectWorkspace(
                    id=9002,
                    project_id=project.id,
                    sequence=2,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
        with session.begin():
            assert require_workspace(
                session, project.id, project.active_workspace_id, writable=True
            )
            other = require_workspace(session, project.id, 9002)
            assert other.archived_at is None and other.deleted_at is None
            with pytest.raises(WorkflowError) as stale:
                require_workspace(session, project.id, other.id, writable=True)
            assert stale.value.code == "workspace_archived"
