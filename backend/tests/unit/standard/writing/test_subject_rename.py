import pytest
from sqlalchemy import func, select

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import EpisodeScriptRevision, Project, ProjectWorkspace
from short_drama.domain.identity.audit.models import AuditEvent
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench


@pytest.mark.parametrize("archived", [False, True])
def test_subject_rename_updates_its_version_and_audit_without_changing_episodes(archived):
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚到来，林晚回头。", outline="林晚的大纲")
        subject = new_subject(session, project, kind="character", name="林晚", summary="记者")
        subjects = SubjectService(session)
        if archived:
            subject = subjects.patch(
                project.id,
                project.active_workspace_id,
                subject.id,
                {"row_version": 1, "archived": True},
            )
        with session.begin():
            audit_count = session.scalar(select(func.count()).select_from(AuditEvent))
        renamed = subjects.patch(
            project.id,
            project.active_workspace_id,
            subject.id,
            {"row_version": subject.row_version, "name": "林晓"},
        )
        assert renamed.name == "林晓" and renamed.row_version == subject.row_version + 1
        assert renamed.updated_at > subject.updated_at and renamed.updated_by == 1
        assert renamed.model_dump(exclude={"name", "row_version", "updated_at", "updated_by"}) == (
            subject.model_dump(exclude={"name", "row_version", "updated_at", "updated_by"})
        )
        assert EpisodeService(session).get(project.id, project.active_workspace_id, episode.id) == (
            episode
        )
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0
            assert session.scalar(select(func.count()).select_from(AuditEvent)) == audit_count + 1
            assert session.get(Project, project.id).row_version == project.row_version
            assert session.get(ProjectWorkspace, project.active_workspace_id).episodes_version == 2


@pytest.mark.parametrize(
    ("name", "version", "code"),
    [("同名", 1, "subject_name_conflict"), ("新名", 2, "entity_version_conflict")],
)
def test_conflicting_name_or_version_preserves_subject_episode_and_audit(name, version, code):
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project, script="林晚走入雨中", outline="林晚的大纲")
        subject = new_subject(session, project, name="林晚", kind="character")
        new_subject(session, project, name="同名", kind="character")
        with session.begin():
            audit_count = session.scalar(select(func.count()).select_from(AuditEvent))
        with pytest.raises(WorkflowError) as rejected:
            SubjectService(session).patch(
                project.id,
                project.active_workspace_id,
                subject.id,
                {"row_version": version, "name": name, "summary": "不应保存"},
            )
        assert rejected.value.code == code
        assert SubjectService(session).get(project.id, project.active_workspace_id, subject.id) == (
            subject
        )
        assert EpisodeService(session).get(project.id, project.active_workspace_id, episode.id) == (
            episode
        )
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0
            assert session.scalar(select(func.count()).select_from(AuditEvent)) == audit_count
