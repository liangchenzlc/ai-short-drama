from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic

import pytest
from sqlalchemy import event, func, select, text

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import EpisodeScriptRevision, Project
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench

pytestmark = pytest.mark.integration


def test_mysql_rename_uses_exact_literal_matches_and_persists_one_revision_per_changed_episode(
    db_session,
):
    p, other = new_workbench(db_session), new_workbench(db_session)
    subject = new_subject(db_session, p, name="A%_\\é", kind="prop")
    exact = new_episode(db_session, p, outline="A%_\\é 大纲", script="A%_\\é A%_\\é")
    missed = new_episode(db_session, p, script="a%_\\é A%_\\É A%_\\e AXY\\é")
    foreign = new_episode(db_session, other, script="A%_\\é")
    removed = new_episode(db_session, p, script="A%_\\é")
    EpisodeService(db_session).delete(
        p.id, p.active_workspace_id, removed.id, row_version=1, episodes_version=4
    )
    subjects = SubjectService(db_session)
    assert subjects.usage(p.id, p.active_workspace_id, subject.id).script_match_episode_count == 1
    subjects.patch(
        p.id,
        p.active_workspace_id,
        subject.id,
        {"row_version": 1, "name": "新名", "rename_mode": "replace_script_mentions"},
    )
    with session_factory(db_session.get_bind())() as session:
        episodes = EpisodeService(session)
        changed = episodes.get(p.id, p.active_workspace_id, exact.id)
        assert changed.script == "新名 新名" and changed.outline == "A%_\\é 大纲"
        assert changed.row_version == 2
        assert episodes.get(p.id, p.active_workspace_id, missed.id) == missed
        assert episodes.get(other.id, other.active_workspace_id, foreign.id) == foreign
        revisions = episodes.revisions(p.id, p.active_workspace_id, exact.id)["items"]
        assert len(revisions) == 1 and revisions[0].source == "rename"
        detail = episodes.revisions(
            p.id, p.active_workspace_id, exact.id, revision_id=revisions[0].id
        )
        assert (detail.before_content, detail.after_content) == ("A%_\\é A%_\\é", "新名 新名")
        assert (detail.before_version, detail.after_version) == (1, 2)
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 1


@pytest.mark.parametrize("failure", ["duplicate", "stale", "oversized", "midway"])
def test_mysql_rejected_rename_rolls_back_subject_all_scripts_and_revisions(db_session, failure):
    p = new_workbench(db_session)
    first = new_episode(db_session, p, script="林晚先到")
    second = new_episode(db_session, p, script="林晚" + "a" * (1024**2 - 6))
    subject = new_subject(db_session, p, name="林晚", kind="character")
    new_subject(db_session, p, name="重名", kind="character")

    def fail_revision(session, _context, _instances):
        if any(
            isinstance(row, EpisodeScriptRevision) and row.episode_id == second.id
            for row in session.new
        ):
            raise RuntimeError("second revision failed")

    if failure == "midway":
        event.listen(db_session, "before_flush", fail_revision)
    try:
        with pytest.raises(RuntimeError if failure == "midway" else WorkflowError) as rejected:
            SubjectService(db_session).patch(
                p.id,
                p.active_workspace_id,
                subject.id,
                {
                    "row_version": 2 if failure == "stale" else 1,
                    "name": {"duplicate": "重名", "oversized": "林晚儿"}.get(failure, "林晓"),
                    "summary": "不应提交",
                    "rename_mode": "replace_script_mentions",
                },
            )
    finally:
        if failure == "midway":
            event.remove(db_session, "before_flush", fail_revision)
    if failure != "midway":
        assert (
            rejected.value.code
            == {
                "duplicate": "subject_name_conflict",
                "stale": "entity_version_conflict",
                "oversized": "validation_error",
            }[failure]
        )
    with session_factory(db_session.get_bind())() as session:
        assert SubjectService(session).get(p.id, p.active_workspace_id, subject.id) == subject
        assert EpisodeService(session).get(p.id, p.active_workspace_id, first.id) == first
        assert EpisodeService(session).get(p.id, p.active_workspace_id, second.id) == second
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0


def test_mysql_rename_blocks_same_project_save_but_not_another_project(db_session):
    p, other = new_workbench(db_session), new_workbench(db_session)
    episode = new_episode(db_session, p, script="林晚走入雨中")
    foreign = new_episode(db_session, other, script="另一个项目")
    subject = new_subject(db_session, p, name="林晚", kind="character")
    factory = session_factory(db_session.get_bind())
    writer_holds_lock, waiter_attempts_lock, release = Event(), Event(), Event()

    def rename():
        with factory() as session:
            session.info.update(request_project=p.id, resource_scope=(None, p.id))

            def hold_before_revision_write(_session, _context, _instances):
                if any(isinstance(row, EpisodeScriptRevision) for row in session.new):
                    writer_holds_lock.set()
                    assert release.wait(timeout=15)

            event.listen(session, "before_flush", hold_before_revision_write)
            return SubjectService(session).patch(
                p.id,
                p.active_workspace_id,
                subject.id,
                {"row_version": 1, "name": "林晓", "rename_mode": "replace_script_mentions"},
            )

    def save(project, target, signal=False):
        with factory() as session:
            session.info.update(request_project=project.id, resource_scope=(None, project.id))

            def attempting(state):
                if (
                    signal
                    and state.is_select
                    and state.statement._for_update_arg is not None
                    and state.bind_mapper.class_ is Project
                ):
                    waiter_attempts_lock.set()

            event.listen(session, "do_orm_execute", attempting)
            started = monotonic()
            try:
                result = EpisodeService(session).patch(
                    project.id,
                    project.active_workspace_id,
                    target.id,
                    {"row_version": 1, "title": "同时保存"},
                )
            except WorkflowError as error:
                result = error
            return result, monotonic() - started

    with ThreadPoolExecutor(max_workers=3) as workers:
        writing = workers.submit(rename)
        try:
            assert writer_holds_lock.wait(timeout=10)
            waiting = workers.submit(save, p, episode, True)
            assert waiter_attempts_lock.wait(timeout=10)
            independent, _elapsed = workers.submit(save, other, foreign).result(timeout=10)
            assert independent.title == "同时保存" and not waiting.done()
            deadline = monotonic() + 5
            with db_session.get_bind().connect() as connection:
                while monotonic() < deadline:
                    lock_waits = connection.scalar(
                        text(
                            "SELECT COUNT(*) FROM performance_schema.data_lock_waits AS w "
                            "JOIN performance_schema.data_locks AS l "
                            "ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID "
                            "WHERE l.OBJECT_SCHEMA=DATABASE() AND l.OBJECT_NAME='projects'"
                        )
                    )
                    if lock_waits:
                        break
                    Event().wait(0.01)
            assert lock_waits >= 1
        finally:
            release.set()
        assert writing.result(timeout=10).name == "林晓"
        stale, waited_seconds = waiting.result(timeout=10)
        assert isinstance(stale, WorkflowError) and stale.code == "entity_version_conflict"
        assert waited_seconds > 0
    assert (
        EpisodeService(db_session).get(p.id, p.active_workspace_id, episode.id).script
        == "林晓走入雨中"
    )
