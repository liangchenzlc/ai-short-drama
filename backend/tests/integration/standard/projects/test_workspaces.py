import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from short_drama.domain import Project, ProjectScript, ShotScript
from short_drama.service.projects.management.project import ProjectService
from tests.support.workbench_fixtures import new_workbench

pytestmark = pytest.mark.integration


def test_standard_project_creates_current_workspace_atomically(db_session):
    project = new_workbench(db_session)
    assert project.model_dump().get("active_workspace_id") is not None
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings
    from short_drama.service.creation.workspaces.access import require_workspace

    with db_session.begin():
        workspace = require_workspace(db_session, project.id, project.active_workspace_id)
        assert workspace.sequence == workspace.episodes_version == 1
        assert workspace.archived_at is None and workspace.deleted_at is None
        assert db_session.get(WorkspaceSettings, workspace.id) is not None
        assert db_session.get(StoryDocument, workspace.id) is not None
        for model in (ProjectScript, ShotScript):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0
        assert db_session.scalar(select(func.count()).select_from(ProjectWorkspace)) == 1


def test_mysql_rejects_cross_project_current_workspace(db_session):
    first, second = new_workbench(db_session), new_workbench(db_session)
    with db_session.get_bind().connect() as connection:
        with pytest.raises(IntegrityError):
            with connection.begin():
                connection.execute(
                    Project.__table__.update()
                    .where(Project.id == first.id)
                    .values(active_workspace_id=second.active_workspace_id)
                )
    assert ProjectService(db_session).get(first.id).active_workspace_id == first.active_workspace_id


def test_initialization_failure_has_no_partial_database_records(db_session, monkeypatch):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    def fail_document(*args, **kwargs):
        raise RuntimeError("document initialization failed")

    monkeypatch.setattr(WorkspaceDAO, "create_story_document", fail_document)
    with pytest.raises(RuntimeError, match="document initialization failed"):
        new_workbench(db_session)
    with db_session.begin():
        for model in (Project, ProjectWorkspace, WorkspaceSettings, StoryDocument):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0


def test_canvas_project_has_no_workspace_and_replays_original_creation(db_session):
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    service = ProjectService(db_session)
    payload = {"name": "画布", "workspace_mode": "infinite_canvas"}
    first = service.create_project(payload, idempotency_key="mysql-canvas-without-workbench")
    replay = service.create_project(payload, idempotency_key="mysql-canvas-without-workbench")
    assert first.id == replay.id and first.primary_canvas_id == replay.primary_canvas_id
    assert first.active_workspace_id is None
    with db_session.begin():
        for model in (ProjectWorkspace, WorkspaceSettings, StoryDocument):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0


def test_explicit_null_audiences_survive_settings_insert(db_session):
    from short_drama.domain import WorkspaceSettings
    from short_drama.service.base import utcnow

    project = new_workbench(db_session)
    with db_session.begin():
        db_session.delete(db_session.get(WorkspaceSettings, project.active_workspace_id))
        db_session.flush()
        settings = WorkspaceSettings(
            workspace_id=project.active_workspace_id,
            audience_gender=None,
            audience_age=None,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db_session.add(settings)
        db_session.flush()
        db_session.expire(settings)
        assert settings.audience_gender is None and settings.audience_age is None
