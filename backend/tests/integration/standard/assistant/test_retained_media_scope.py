"""Retained media undo uses real InnoDB rows and Project-first short transactions."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker

from short_drama.db.session import AppSession
from short_drama.domain import Project, ShotScript, ShotVideo
from short_drama.domain.assistant.tasks.task import AgentTask
from short_drama.service.assistant.tasks.task import AssistantTaskService
from short_drama.service.creation.storyboard.videos.video_admission import _video_state
from tests.support.integration.identity import actor
from tests.support.retained_media_fixtures import selected_video_change
from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench
from tests.unit.standard.assistant.test_creation_history_scope import assistant_history


def retained_video(db_session, *, project_bound=True):
    p = new_workbench(db_session)
    e = new_episode(db_session, p)
    shot = new_shot(db_session, p, e)
    change = selected_video_change(db_session, p, shot)
    history = assistant_history(
        db_session,
        p,
        workspace_id=p.active_workspace_id,
        episode_id=e.id,
        tool_name="workbench__submit_generation_batch",
        changes=[change],
        project_bound=project_bound,
    )
    return p, shot, change, history


def test_mysql_current_video_undo_selects_original_history_and_preserves_physical_rows(db_session):
    p, shot, change, history = retained_video(db_session)
    service = AssistantTaskService(db_session, SimpleNamespace(agent_enabled=True))
    preview = service.undo_preview(history.operation.id)
    assert preview.items[0].allowed
    service.undo_batch(
        history.operation.id,
        {
            "preview_hash": preview.preview_hash,
            "selected_keys": [preview.items[0].key],
        },
        "mysql-video-history-undo",
    )
    with db_session.begin():
        state = _video_state(db_session, db_session.get(ShotScript, shot.id))
        assert state["video"] == change["before"]["video"]
        assert int(state["row_version"]) == int(change["after"]["row_version"]) + 1
    with db_session.get_bind().connect() as physical:
        rows = physical.execute(
            select(ShotVideo.__table__).where(ShotVideo.shot_id == shot.id)
        ).all()
        assert len(rows) == 2
        assert sum(row.active_slot == 1 for row in rows) == 1
        assert next(row for row in rows if row.active_slot == 1).id == int(
            change["before"]["video"]["id"]
        )


def test_mysql_undo_waits_for_project_before_locking_assistant_task(db_session):
    p, _shot, _change, history = retained_video(db_session, project_bound=False)
    engine = db_session.get_bind()
    factory = sessionmaker(
        engine, class_=AppSession, expire_on_commit=False, info={"actor": actor()}
    )
    attempting_project = Event()

    def watch(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().startswith("SELECT projects.") and "FOR UPDATE" in statement:
            attempting_project.set()

    def preview():
        with factory() as session:
            return AssistantTaskService(session, SimpleNamespace(agent_enabled=True)).undo_preview(
                history.operation.id
            )

    with factory() as writer, ThreadPoolExecutor(max_workers=1) as pool:
        with writer.begin():
            writer.get(Project, p.id, with_for_update=True)
            event.listen(engine, "before_cursor_execute", watch)
            future = pool.submit(preview)
            try:
                assert attempting_project.wait(10), "undo never reached its Project lock"
                # A project-first writer must not wait behind undo's assistant-task lock.
                writer.get(AgentTask, history.task.id, with_for_update=True)
            finally:
                event.remove(engine, "before_cursor_execute", watch)
        result = future.result(timeout=15)
        assert result.items[0].allowed
