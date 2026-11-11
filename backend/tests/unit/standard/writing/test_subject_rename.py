import pytest
from sqlalchemy import event, func, select

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import Episode, EpisodeScriptRevision, Project, ProjectWorkspace
from short_drama.domain.identity.audit.models import AuditEvent
from short_drama.service.base import utcnow
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService
from short_drama.utils.snowflake import next_id
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench
from tests.unit.standard.writing.test_workspace_settings import settings_payload


def test_replace_only_loads_matching_active_scripts_and_retains_before_after_revisions():
    with generation_session() as session:
        p, other = new_workbench(session), new_workbench(session)
        first = new_episode(session, p, outline="林晚的大纲", script="林晚走入雨中，林晚回头。")
        second = new_episode(session, p, script="这是林晚的信。")
        missed = new_episode(session, p, title="林晚", outline="林晚", script="没有这个名字")
        removed = new_episode(session, p, script="林晚的旧集")
        foreign = new_episode(session, other, script="林晚的另一个项目")
        episodes = EpisodeService(session)
        episodes.delete(p.id, p.active_workspace_id, removed.id, row_version=1, episodes_version=5)
        settings = WorkspaceSettingsService(session)
        saved_source = settings.save(
            p.id,
            p.active_workspace_id,
            settings_payload(settings.get(p.id, p.active_workspace_id), source_text="林晚的原文"),
        )
        story = StoryDocumentService(session).patch(
            p.id, p.active_workspace_id, {"row_version": 1, "global_outline": "林晚的全局大纲"}
        )
        subject = new_subject(session, p, name="林晚", kind="character")
        subjects = SubjectService(session)
        subjects.patch(
            p.id, p.active_workspace_id, subject.id, {"row_version": 1, "archived": True}
        )
        session.expunge_all()
        loaded = []

        def loaded_episode(_session, entity):
            if isinstance(entity, Episode):
                loaded.append(entity.id)

        event.listen(session, "loaded_as_persistent", loaded_episode)
        try:
            renamed = subjects.patch(
                p.id,
                p.active_workspace_id,
                subject.id,
                {"row_version": 2, "name": "林晓", "rename_mode": "replace_script_mentions"},
            )
        finally:
            event.remove(session, "loaded_as_persistent", loaded_episode)
        matching_ids = set(loaded)
        assert renamed.name == "林晓" and renamed.archived and renamed.row_version == 3
        for before, expected in [(first, "林晓走入雨中，林晓回头。"), (second, "这是林晓的信。")]:
            after = episodes.get(p.id, p.active_workspace_id, before.id)
            assert after.script == expected and after.outline == before.outline
            assert after.row_version == before.row_version + 1
            assert after.shots_version == before.shots_version
            revisions = episodes.revisions(p.id, p.active_workspace_id, before.id)["items"]
            assert len(revisions) == 1
            detail = episodes.revisions(
                p.id, p.active_workspace_id, before.id, revision_id=revisions[0].id
            )
            assert (detail.source, detail.before_version, detail.after_version) == ("rename", 1, 2)
            assert detail.before_content == before.script and detail.after_content == expected
        assert matching_ids == {first.id, second.id}
        assert episodes.get(p.id, p.active_workspace_id, missed.id) == missed
        assert episodes.get(other.id, other.active_workspace_id, foreign.id) == foreign
        assert settings.get(p.id, p.active_workspace_id) == saved_source
        assert StoryDocumentService(session).get(p.id, p.active_workspace_id) == story
        with session.begin():
            assert (
                session.connection().scalar(
                    select(Episode.__table__.c.script).where(Episode.__table__.c.id == removed.id)
                )
                == "林晚的旧集"
            )
            assert session.get(Project, p.id).row_version == p.row_version
            assert session.get(ProjectWorkspace, p.active_workspace_id).episodes_version == 6
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 2


def test_literal_replacement_and_usage_share_case_accent_and_wildcard_semantics():
    with generation_session() as session:
        p = new_workbench(session)
        subject = new_subject(session, p, name="A%_\\é", kind="prop")
        exact = new_episode(session, p, script="A%_\\é A%_\\é")
        missed = new_episode(session, p, script="a%_\\é A%_\\É A%_\\e AXY\\é")
        service = SubjectService(session)
        assert (
            service.usage(p.id, p.active_workspace_id, subject.id).script_match_episode_count == 1
        )
        service.patch(
            p.id,
            p.active_workspace_id,
            subject.id,
            {"row_version": 1, "name": "新名", "rename_mode": "replace_script_mentions"},
        )
        episodes = EpisodeService(session)
        assert episodes.get(p.id, p.active_workspace_id, exact.id).script == "新名 新名"
        assert episodes.get(p.id, p.active_workspace_id, missed.id) == missed


@pytest.mark.parametrize(
    ("name", "version", "code"),
    [("同名", 1, "subject_name_conflict"), ("新名", 2, "entity_version_conflict")],
)
def test_conflicting_name_or_version_leaves_subject_scripts_and_revisions_unchanged(
    name, version, code
):
    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p, script="林晚走入雨中")
        subject = new_subject(session, p, name="林晚", kind="character")
        new_subject(session, p, name="同名", kind="character")
        with pytest.raises(WorkflowError) as rejected:
            SubjectService(session).patch(
                p.id,
                p.active_workspace_id,
                subject.id,
                {
                    "row_version": version,
                    "name": name,
                    "summary": "不应保存",
                    "rename_mode": "replace_script_mentions",
                },
            )
        assert rejected.value.code == code
        assert SubjectService(session).get(p.id, p.active_workspace_id, subject.id) == subject
        assert EpisodeService(session).get(p.id, p.active_workspace_id, episode.id) == episode
        assert EpisodeService(session).revisions(p.id, p.active_workspace_id, episode.id) == {
            "items": []
        }


def test_oversized_replacement_rolls_back_earlier_episode_and_subject_edits():
    with generation_session() as session:
        p = new_workbench(session)
        first = new_episode(session, p, script="林晚先到")
        full = new_episode(session, p, script="林晚" + "a" * (1024**2 - 6))
        subject = new_subject(session, p, name="林晚", kind="character")
        with pytest.raises(WorkflowError) as rejected:
            SubjectService(session).patch(
                p.id,
                p.active_workspace_id,
                subject.id,
                {
                    "row_version": 1,
                    "name": "林晚儿",
                    "summary": "不应保存",
                    "rename_mode": "replace_script_mentions",
                },
            )
        assert rejected.value.status_code == 422 and rejected.value.code == "validation_error"
        assert SubjectService(session).get(p.id, p.active_workspace_id, subject.id) == subject
        episodes = EpisodeService(session)
        assert episodes.get(p.id, p.active_workspace_id, first.id) == first
        assert episodes.get(p.id, p.active_workspace_id, full.id) == full
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0


def test_midway_revision_failure_rolls_back_all_writes():
    with generation_session() as session:
        p = new_workbench(session)
        first = new_episode(session, p, script="林晚先到")
        second = new_episode(session, p, script="林晚随后到")
        subject = new_subject(session, p, name="林晚", kind="character")

        def fail_second_revision(_session, _context, _instances):
            if any(
                isinstance(row, EpisodeScriptRevision) and row.episode_id == second.id
                for row in session.new
            ):
                raise RuntimeError("second revision failed")

        event.listen(session, "before_flush", fail_second_revision)
        try:
            with pytest.raises(RuntimeError, match="second revision failed"):
                SubjectService(session).patch(
                    p.id,
                    p.active_workspace_id,
                    subject.id,
                    {"row_version": 1, "name": "林晓", "rename_mode": "replace_script_mentions"},
                )
        finally:
            event.remove(session, "before_flush", fail_second_revision)
        assert SubjectService(session).get(p.id, p.active_workspace_id, subject.id) == subject
        episodes = EpisodeService(session)
        assert episodes.get(p.id, p.active_workspace_id, first.id) == first
        assert episodes.get(p.id, p.active_workspace_id, second.id) == second
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0


def test_rename_does_not_touch_archived_workspaces_in_the_same_project():
    with generation_session() as session:
        p = new_workbench(session)
        old = new_episode(session, p, script="林晚的归档正文")
        with session.begin():
            session.get(ProjectWorkspace, p.active_workspace_id).archived_at = utcnow()
            current = ProjectWorkspace(
                id=next_id(),
                project_id=p.id,
                sequence=2,
                episodes_version=1,
                created_at=utcnow(),
                updated_at=utcnow(),
                created_by=1,
                updated_by=1,
            )
            session.add(current)
            session.flush()
            session.get(Project, p.id).active_workspace_id = current.id
            current_id = current.id
        active = p.model_copy(update={"active_workspace_id": current_id})
        episode = new_episode(session, active, script="林晚的当前正文")
        subject = new_subject(session, active, name="林晚", kind="character")
        service = SubjectService(session)
        service.patch(
            p.id,
            current_id,
            subject.id,
            {"row_version": 1, "name": "林晓", "rename_mode": "replace_script_mentions"},
        )
        assert EpisodeService(session).get(p.id, p.active_workspace_id, old.id) == old
        assert EpisodeService(session).get(p.id, current_id, episode.id).script == "林晓的当前正文"


def test_explicit_replace_with_unchanged_name_is_a_noop():
    with generation_session() as session:
        p = new_workbench(session)
        episode = new_episode(session, p, script="林晚走入雨中")
        subject = new_subject(session, p, name="林晚", kind="character")
        saved = SubjectService(session).patch(
            p.id,
            p.active_workspace_id,
            subject.id,
            {"row_version": 1, "name": "林晚", "rename_mode": "replace_script_mentions"},
        )
        assert saved == subject
        assert EpisodeService(session).get(p.id, p.active_workspace_id, episode.id) == episode
        assert EpisodeService(session).revisions(p.id, p.active_workspace_id, episode.id) == {
            "items": []
        }


def test_rename_keeps_long_scripts_out_of_write_parameters_and_parent_scope_queries():
    with generation_session() as session:
        p = new_workbench(session)
        new_episode(session, p, script="林晚走入雨中。" * 1000)
        subject = new_subject(session, p, name="林晚", kind="character")
        with session.begin():
            audit_count = session.scalar(select(func.count()).select_from(AuditEvent))
        long_parameters, full_script_selects = [], []

        def capture(_connection, _cursor, _statement, _parameters, context, _many):
            if context.isinsert or context.isupdate:
                if context.compiled.statement.table.name in {
                    "episodes",
                    "episode_script_revisions",
                }:
                    for parameters in context.compiled_parameters:
                        long_parameters.extend(
                            value
                            for value in parameters.values()
                            if isinstance(value, str) and len(value) > 255
                        )
            elif context.compiled is not None:
                for column in context.compiled._result_columns:
                    if any(value is Episode.__table__.c.script for value in column.objects):
                        full_script_selects.append(context.compiled.statement)

        event.listen(session.get_bind(), "before_cursor_execute", capture)
        try:
            SubjectService(session).patch(
                p.id,
                p.active_workspace_id,
                subject.id,
                {"row_version": 1, "name": "林晓", "rename_mode": "replace_script_mentions"},
            )
        finally:
            event.remove(session.get_bind(), "before_cursor_execute", capture)
        assert long_parameters == []
        assert len(full_script_selects) == 1
        with session.begin():
            assert session.scalar(select(func.count()).select_from(AuditEvent)) == audit_count + 3
