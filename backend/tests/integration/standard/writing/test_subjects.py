from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from short_drama.core.exceptions import BusinessError, NotFound, WorkflowError
from short_drama.domain import Project, ProjectWorkspace, Subject
from short_drama.service.base import utcnow
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.utils.snowflake import next_id
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench

pytestmark = pytest.mark.integration


def test_mysql_binary_name_key_uniqueness_keeps_accents_and_lowercase_distinctness(db_session):
    p = new_workbench(db_session)
    plain = new_subject(db_session, p, kind="character", name="e")
    accented = new_subject(db_session, p, kind="character", name="é")
    sharp = new_subject(db_session, p, kind="character", name="ß")
    double = new_subject(db_session, p, kind="character", name="ss")
    assert len({plain.id, accented.id, sharp.id, double.id}) == 4
    with db_session.begin():
        row = db_session.get(Subject, plain.id)
        duplicate = {column.name: getattr(row, column.name) for column in Subject.__table__.columns}
    duplicate.update(id=next_id(), creation_key=None, creation_hash=None)
    with pytest.raises(IntegrityError), db_session.get_bind().begin() as connection:
        connection.execute(Subject.__table__.insert().values(**duplicate))
    with db_session.get_bind().connect() as connection:
        column = connection.execute(
            text(
                "SELECT collation_name,character_maximum_length FROM information_schema.columns "
                "WHERE table_schema=DATABASE() AND table_name='subjects' AND column_name='name_key'"
            )
        ).one()
    assert column == ("utf8mb4_0900_bin", 255)
    archived = SubjectService(db_session).patch(
        p.id, p.active_workspace_id, plain.id, {"row_version": 1, "archived": True}
    )
    assert archived.archived
    with pytest.raises(WorkflowError) as conflict:
        new_subject(db_session, p, kind="character", name=" Ｅ ")
    assert conflict.value.code == "subject_name_conflict"
    assert conflict.value.details == {"existing_subject_id": plain.id, "archived": True}


def test_mysql_literal_usage_is_case_accent_and_wildcard_sensitive(db_session):
    p, other = new_workbench(db_session), new_workbench(db_session)
    subject = new_subject(db_session, p, kind="prop", name="A%_\\é")
    exact = new_episode(db_session, p, script="A%_\\é 与 A%_\\é")
    new_episode(db_session, p, script="a%_\\é A%_\\É A%_\\e AXY\\é")
    removed = new_episode(db_session, p, script="A%_\\é")
    EpisodeService(db_session).delete(
        p.id, p.active_workspace_id, removed.id, row_version=1, episodes_version=4
    )
    new_episode(db_session, other, script="A%_\\é")
    service = SubjectService(db_session)
    assert service.usage(p.id, p.active_workspace_id, subject.id).model_dump() == {
        "bound_asset_count": 0,
        "script_match_episode_count": 1,
    }
    saved = service.patch(
        p.id, p.active_workspace_id, subject.id, {"row_version": 1, "name": "新名"}
    )
    assert saved.row_version == 2
    assert service.usage(p.id, p.active_workspace_id, subject.id).script_match_episode_count == 0
    assert (
        EpisodeService(db_session).get(p.id, p.active_workspace_id, exact.id).script
        == "A%_\\é 与 A%_\\é"
    )


def test_mysql_concurrent_normalized_names_return_one_subject_and_one_domain_conflict(db_session):
    p = new_workbench(db_session)
    factory, barrier = session_factory(db_session.get_bind()), Barrier(2)

    def create(name):
        with factory() as session:
            barrier.wait(timeout=10)
            try:
                subject, created = SubjectService(session).create(
                    p.id,
                    p.active_workspace_id,
                    {"kind": "character", "name": name},
                    idempotency_key=name,
                )
                assert created
                return subject
            except WorkflowError as error:
                return error

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(create, ["Alice", " Ａ l i c e "]))
    successful = [result for result in outcomes if not isinstance(result, WorkflowError)]
    conflicts = [result for result in outcomes if isinstance(result, WorkflowError)]
    assert len(successful) == len(conflicts) == 1
    assert conflicts[0].code == "subject_name_conflict"
    assert conflicts[0].details == {"existing_subject_id": successful[0].id, "archived": False}
    assert SubjectService(db_session).list(p.id, p.active_workspace_id).total == 1


def test_mysql_subject_text_capacity_is_preserved_and_archived_workspace_is_read_only(db_session):
    p = new_workbench(db_session)
    summary = "🙂" * 16383 + "abc"
    description = "🙂" * (1024**2 // 4)
    subject = new_subject(
        db_session, p, kind="character", name="长资料", summary=summary, description=description
    )
    with session_factory(db_session.get_bind())() as other:
        read = SubjectService(other).get(p.id, p.active_workspace_id, subject.id)
        assert read.summary == summary and read.description == description
    service = SubjectService(db_session)
    archived = service.patch(
        p.id, p.active_workspace_id, subject.id, {"row_version": 1, "archived": True}
    )
    renamed = service.patch(
        p.id, p.active_workspace_id, subject.id, {"row_version": 2, "name": "仍可编辑"}
    )
    assert archived.archived and renamed.archived and renamed.row_version == 3
    with db_session.begin():
        db_session.get(ProjectWorkspace, p.active_workspace_id).archived_at = utcnow()
    assert service.get(p.id, p.active_workspace_id, subject.id) == renamed
    with pytest.raises(WorkflowError) as frozen:
        service.patch(
            p.id, p.active_workspace_id, subject.id, {"row_version": 3, "archived": False}
        )
    assert frozen.value.code == "workspace_archived"
    with pytest.raises(NotFound):
        service.patch(p.id, p.active_workspace_id, next_id(), {"row_version": 1})


@pytest.mark.parametrize(
    ("operation", "request_context", "with_actor"),
    [("create", True, True), ("patch", True, True), ("patch", False, False)],
)
def test_mysql_project_lock_precedes_snapshot_for_http_and_internal_writes(
    db_session, operation, request_context, with_actor
):
    p = new_workbench(db_session)
    first = new_subject(db_session, p, kind="character", name="甲")
    second = new_subject(db_session, p, kind="character", name="乙")
    factory = session_factory(db_session.get_bind())
    writer_ready, waiter_attempting_lock = Event(), Event()

    def writer():
        with factory() as session:

            def pause_before_flush(_session, _context, _instances):
                if not writer_ready.is_set():
                    writer_ready.set()
                    assert waiter_attempting_lock.wait(timeout=15)

            event.listen(session, "before_flush", pause_before_flush)
            return SubjectService(session).patch(
                p.id, p.active_workspace_id, first.id, {"row_version": 1, "name": "共同名"}
            )

    def waiter():
        with factory() as session:
            if request_context:
                # Same trusted metadata installed by get_session for project HTTP routes.
                session.info.update(request_project=p.id, resource_scope=(None, p.id))
            if not with_actor:
                session.info.pop("actor")

            def before_project_lock(state):
                if (
                    not waiter_attempting_lock.is_set()
                    and state.is_select
                    and state.statement._for_update_arg is not None
                    and state.bind_mapper.class_ is Project
                ):
                    waiter_attempting_lock.set()

            event.listen(session, "do_orm_execute", before_project_lock)
            try:
                if operation == "create":
                    return SubjectService(session).create(
                        p.id,
                        p.active_workspace_id,
                        {"kind": "character", "name": "共同名"},
                        idempotency_key="waiter",
                    )
                return SubjectService(session).patch(
                    p.id, p.active_workspace_id, second.id, {"row_version": 1, "name": "共同名"}
                )
            except BusinessError as error:
                return error

    with ThreadPoolExecutor(max_workers=2) as workers:
        writing = workers.submit(writer)
        assert writer_ready.wait(timeout=15)
        waiting = workers.submit(waiter)
        result = waiting.result(timeout=20)
        assert writing.result(timeout=20).name == "共同名"
    assert isinstance(result, WorkflowError) and result.code == "subject_name_conflict"
    assert result.details == {"existing_subject_id": first.id, "archived": False}
    assert SubjectService(db_session).get(p.id, p.active_workspace_id, second.id) == second
