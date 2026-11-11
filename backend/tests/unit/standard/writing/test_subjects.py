import re
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import event, func, select, update

from short_drama.core.exceptions import BusinessError, NotFound, WorkflowError
from short_drama.db.scope.resource_scope import scope_of
from short_drama.domain import Asset, Project, ProjectWorkspace, Subject
from short_drama.service.base import utcnow
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.support.generation_fixtures import generation_session
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench
from tests.unit.standard.writing.test_episodes import selected_columns


@pytest.mark.parametrize("duplicate", ["alice", "ＡＬＩＣＥ", " A\tl I\nc e "])
def test_normalized_names_conflict_with_archived_subjects_only_in_the_same_kind(duplicate):
    with generation_session() as session:
        p, other = new_workbench(session), new_workbench(session)
        original = new_subject(session, p, name="Alice", kind="character")
        service = SubjectService(session)
        archived = service.patch(
            p.id, p.active_workspace_id, original.id, {"row_version": 1, "archived": True}
        )
        with pytest.raises(WorkflowError) as conflict:
            new_subject(session, p, name=duplicate, kind="character")
        assert conflict.value.code == "subject_name_conflict"
        assert conflict.value.details == {"existing_subject_id": original.id, "archived": True}
        assert new_subject(session, p, name=duplicate, kind="scene").kind == "scene"
        assert (
            new_subject(session, other, name=duplicate, kind="character").workspace_id
            == other.active_workspace_id
        )
        renamed = service.patch(
            p.id,
            p.active_workspace_id,
            original.id,
            {"row_version": archived.row_version, "name": "林晓"},
        )
        assert renamed.archived and renamed.name == "林晓"
        assert not service.patch(
            p.id,
            p.active_workspace_id,
            original.id,
            {"row_version": renamed.row_version, "archived": False},
        ).archived


def test_name_collision_does_not_partially_update_profile_or_archive():
    with generation_session() as session:
        p = new_workbench(session)
        first = new_subject(session, p, name="甲", kind="character")
        second = new_subject(session, p, name="乙", kind="character", profile={"gender": "女"})
        service = SubjectService(session)
        with pytest.raises(WorkflowError) as conflict:
            service.patch(
                p.id,
                p.active_workspace_id,
                second.id,
                {"row_version": 1, "name": "甲", "archived": True, "profile": {"gender": "男"}},
            )
        assert conflict.value.code == "subject_name_conflict"
        assert conflict.value.details == {"existing_subject_id": first.id, "archived": False}
        assert service.get(p.id, p.active_workspace_id, second.id) == second
        with session.begin():
            assert session.scalar(select(func.count()).select_from(Asset)) == 0


def test_unchanged_subject_keeps_its_version_and_audit_and_archival_maps_time():
    with generation_session() as session:
        p = new_workbench(session)
        subject = new_subject(
            session, p, name="旧信", kind="prop", profile={"owner": "林晚、多人共用"}
        )
        service = SubjectService(session)
        assert (
            service.patch(
                p.id,
                p.active_workspace_id,
                subject.id,
                {"row_version": 1, "name": "旧信", "archived": False},
            )
            == subject
        )
        saved = service.patch(
            p.id, p.active_workspace_id, subject.id, {"row_version": 1, "archived": True}
        )
        assert saved.row_version == 2
        with session.begin():
            archived_at = session.get(Subject, subject.id).archived_at
            assert archived_at is not None
            assert session.get(Subject, subject.id).profile == {"owner": "林晚、多人共用"}
            assert session.get(Project, p.id).row_version == p.row_version
            assert session.get(ProjectWorkspace, p.active_workspace_id).episodes_version == 1
        assert (
            service.patch(
                p.id, p.active_workspace_id, subject.id, {"row_version": 2, "archived": True}
            )
            == saved
        )
        restored = service.patch(
            p.id, p.active_workspace_id, subject.id, {"row_version": 2, "archived": False}
        )
        assert restored.row_version == 3 and not restored.archived
        with session.begin():
            assert session.get(Subject, subject.id).archived_at is None


def test_usage_is_exact_literal_per_active_episode_and_list_never_loads_episode_text():
    with generation_session() as session:
        p, other = new_workbench(session), new_workbench(session)
        exact = new_subject(session, p, name="A%_\\é", kind="prop")
        other_name = new_subject(session, p, name="A%_\\e", kind="prop")
        episode = new_episode(session, p, script="A%_\\é 和 A%_\\é")
        new_episode(session, p, script="a%_\\é A%_\\É AXY\\é A%_\\e")
        removed = new_episode(session, p, script="A%_\\é")
        EpisodeService(session).delete(
            p.id, p.active_workspace_id, removed.id, row_version=1, episodes_version=4
        )
        new_episode(session, other, script="A%_\\é")
        service = SubjectService(session)
        with selected_columns(session) as columns:
            assert service.usage(p.id, p.active_workspace_id, exact.id).model_dump() == {
                "bound_asset_count": 0,
                "script_match_episode_count": 1,
            }
        assert not {("episodes", "script"), ("episodes", "outline")} & columns
        episode_queries = []

        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if re.search(r"\bepisodes\b", statement, re.IGNORECASE):
                episode_queries.append(statement)

        event.listen(session.get_bind(), "before_cursor_execute", capture)
        try:
            page = service.list(p.id, p.active_workspace_id)
        finally:
            event.remove(session.get_bind(), "before_cursor_execute", capture)
        assert page.total == 2 and episode_queries == []
        assert (
            service.usage(p.id, p.active_workspace_id, other_name.id).script_match_episode_count
            == 1
        )
        renamed = service.patch(
            p.id, p.active_workspace_id, exact.id, {"row_version": 1, "name": "新道具"}
        )
        assert renamed.row_version == 2
        assert service.usage(p.id, p.active_workspace_id, exact.id).script_match_episode_count == 0
        assert (
            EpisodeService(session).get(p.id, p.active_workspace_id, episode.id).script
            == "A%_\\é 和 A%_\\é"
        )
        assert EpisodeService(session).revisions(p.id, p.active_workspace_id, episode.id) == {
            "items": []
        }


def test_replays_return_current_subject_and_do_not_cross_workspace_intents():
    with generation_session() as session:
        p, other = new_workbench(session), new_workbench(session)
        service = SubjectService(session)
        values = {"kind": "scene", "name": "车站"}
        created, fresh = service.create(p.id, p.active_workspace_id, values, idempotency_key="same")
        archived = service.patch(
            p.id, p.active_workspace_id, created.id, {"row_version": 1, "archived": True}
        )
        repeated, fresh_again = service.create(
            p.id, p.active_workspace_id, values, idempotency_key="same"
        )
        assert fresh and not fresh_again and repeated == archived
        with pytest.raises(WorkflowError) as conflict:
            service.create(other.id, other.active_workspace_id, values, idempotency_key="same")
        assert conflict.value.code == "idempotency_conflict"
        with pytest.raises(ValidationError):
            service.patch(
                p.id, p.active_workspace_id, created.id, {"row_version": 2, "kind": "prop"}
            )
        assert service.get(p.id, p.active_workspace_id, created.id) == archived


def test_subjects_inherit_workspace_owner_scope_and_archived_workspace_write_guards():
    with generation_session() as session:
        p, other = new_workbench(session), new_workbench(session)
        subject = new_subject(session, p, name="主体", kind="character")
        service = SubjectService(session)
        for operation in [
            lambda: service.get(other.id, other.active_workspace_id, subject.id),
            lambda: service.usage(other.id, other.active_workspace_id, subject.id),
            lambda: service.patch(
                other.id, other.active_workspace_id, subject.id, {"row_version": 1}
            ),
        ]:
            with pytest.raises(NotFound):
                operation()
        session.info["invocation_scope"] = SimpleNamespace(project_ids=frozenset({other.id}))
        with session.begin():
            assert session.scalar(select(Subject)) is None
        session.info.pop("invocation_scope")
        session.info["actor"] = actor(2)
        with session.begin():
            assert session.scalar(select(Subject)) is None
        session.info.pop("actor")
        with session.begin():
            assert scope_of(session, session.get(Subject, subject.id)) == (None, p.id)
        session.info["actor"] = actor()
        with session.begin():
            session.get(ProjectWorkspace, p.active_workspace_id).archived_at = utcnow()
        assert service.get(p.id, p.active_workspace_id, subject.id) == subject
        for operation in [
            lambda: service.patch(p.id, p.active_workspace_id, subject.id, {"row_version": 1}),
            lambda: new_subject(session, p, name="新主体", kind="prop"),
        ]:
            with pytest.raises(WorkflowError) as archived:
                operation()
            assert archived.value.code == "workspace_archived"
        with pytest.raises(WorkflowError) as bulk, session.begin():
            session.execute(update(Subject).values(name="绕过"))
        assert bulk.value.code == "guarded_workspace_bulk_write"
        with pytest.raises(WorkflowError) as direct, session.begin():
            session.get(Subject, subject.id).description = "直接写入"
            session.flush()
        assert direct.value.code == "workspace_archived"
        with pytest.raises(BusinessError):
            service.delete(subject.id)
