import pytest
from sqlalchemy import func, select

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import EpisodeScriptRevision
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench

pytestmark = pytest.mark.integration


def test_mysql_subject_rename_preserves_old_name_in_full_sized_script_and_outline(db_session):
    project = new_workbench(db_session)
    subject = new_subject(db_session, project, name="林晚", kind="character")
    text = "林晚" + "a" * (1024**2 - 6)
    episode = new_episode(db_session, project, script=text, outline=text)
    renamed = SubjectService(db_session).patch(
        project.id,
        project.active_workspace_id,
        subject.id,
        {"row_version": 1, "name": "林晚儿"},
    )
    assert renamed.name == "林晚儿" and renamed.row_version == 2
    assert renamed.updated_at > subject.updated_at and renamed.updated_by == 1
    with session_factory(db_session.get_bind())() as session:
        assert SubjectService(session).get(project.id, project.active_workspace_id, subject.id) == (
            renamed
        )
        assert EpisodeService(session).get(project.id, project.active_workspace_id, episode.id) == (
            episode
        )
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0


@pytest.mark.parametrize(
    ("name", "version", "code"),
    [("同名", 1, "subject_name_conflict"), ("新名", 2, "entity_version_conflict")],
)
def test_mysql_rejected_rename_preserves_subject_episode_and_revisions(
    db_session, name, version, code
):
    project = new_workbench(db_session)
    episode = new_episode(db_session, project, script="林晚走入雨中", outline="林晚的大纲")
    subject = new_subject(db_session, project, name="林晚", kind="character")
    new_subject(db_session, project, name="同名", kind="character")
    with pytest.raises(WorkflowError) as rejected:
        SubjectService(db_session).patch(
            project.id,
            project.active_workspace_id,
            subject.id,
            {"row_version": version, "name": name, "summary": "不应保存"},
        )
    assert rejected.value.code == code
    with session_factory(db_session.get_bind())() as session:
        assert SubjectService(session).get(project.id, project.active_workspace_id, subject.id) == (
            subject
        )
        assert EpisodeService(session).get(project.id, project.active_workspace_id, episode.id) == (
            episode
        )
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0
