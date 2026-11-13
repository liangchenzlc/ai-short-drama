"""Real MySQL opposing media lock paths and measurement timing boundaries."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import event, text

from scripts.measure_workbench import Metrics
from short_drama.core.config import Settings
from short_drama.core.exceptions import BusinessError
from short_drama.service.media.image_groups.uploads import ImageUploadService
from short_drama.service.media.image_tools.operations import ImageOperationService
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_asset, new_episode, new_workbench
from tests.unit.standard.assets.test_manual_images import VersionedStorage, selection, upload_files

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("entry", ["primary", "operation"])
def test_same_group_scoped_withdraw_and_internal_write_do_not_deadlock(db_session, entry):
    project = new_workbench(db_session)
    asset = new_asset(db_session, project, kind="scene", name="同组竞争")
    config, storage = Settings(_env_file=None), VersionedStorage()
    images = ImageUploadService(db_session, config, storage)
    group = images.upload_asset(project.id, project.active_workspace_id, asset.id, upload_files(1))
    images.primary_for_scope(
        "asset",
        project.id,
        project.active_workspace_id,
        asset.id,
        selection(group.model_dump(mode="json")),
    )
    current = images.detail(group.id)
    engine, factory = db_session.get_bind(), session_factory(db_session.get_bind())
    scoped_ready, release_scoped = Event(), Event()
    with engine.connect() as connection:
        mysql_version = connection.scalar(text("SELECT VERSION()"))
    evidence = {
        "entry": entry,
        "database": engine.url.database,
        "mysql_version": mysql_version,
        "sql": [],
        "locks": [],
    }

    def run(role):
        connection_info = []
        with factory() as session:

            @event.listens_for(session, "after_begin")
            def identify(_session, _transaction, connection):
                connection.info["task21_role"] = role
                connection_info.append(connection.info)

            try:
                if role == "scoped":
                    ImageUploadService(session, config, storage).remove_current(
                        "asset",
                        project.id,
                        project.active_workspace_id,
                        asset.id,
                        row_version=int(current["target_version"]),
                    )
                    return "withdrawn"
                if entry == "primary":
                    ImageUploadService(session, config, storage).primary(
                        group.id, {k: v for k, v in selection(current).items() if k != "group_id"}
                    )
                else:
                    ImageOperationService(session, config, storage).create_operation(
                        {
                            "item_id": group.items[0].id,
                            "expected_item_version": 1,
                            "operation_type": "crop",
                            "parameters": {"width": 0.5},
                        },
                        f"same-group-{uuid4().hex}",
                    )
                return "written"
            except BusinessError as error:
                return error.code
            finally:
                for info in connection_info:
                    info.pop("task21_role", None)

    def observe(connection, _cursor, statement, parameters, _context, _many):
        role = connection.info.get("task21_role")
        if role == "scoped" and "FROM image_groups" in statement and "FOR UPDATE" in statement:
            if not scoped_ready.is_set():
                scoped_ready.set()
                assert release_scoped.wait(15)
        if role == "internal" and "FOR UPDATE" in statement:
            evidence["internal_connection"] = connection.connection.dbapi_connection.thread_id()
            evidence["sql"].append({"statement": statement, "parameters": parameters})

    event.listen(engine, "before_cursor_execute", observe)
    try:
        with ThreadPoolExecutor(max_workers=2) as workers, engine.connect() as observer:
            scoped = workers.submit(run, "scoped")
            assert scoped_ready.wait(10)
            internal = workers.submit(run, "internal")
            try:
                deadline = monotonic() + 10
                while monotonic() < deadline:
                    locks = list(
                        observer.execute(
                            text(
                                "SELECT t.PROCESSLIST_ID AS connection_id,"
                                "l.OBJECT_NAME AS table_name,l.INDEX_NAME AS index_name,"
                                "l.LOCK_MODE AS mode,l.LOCK_STATUS AS status,"
                                "l.LOCK_DATA AS row_key FROM performance_schema.data_locks l "
                                "LEFT JOIN performance_schema.threads t ON t.THREAD_ID=l.THREAD_ID "
                                "WHERE l.OBJECT_SCHEMA=:schema"
                            ),
                            {"schema": engine.url.database},
                        ).mappings()
                    )
                    evidence["locks"] = [dict(row) for row in locks]
                    if any(
                        row["connection_id"] == evidence.get("internal_connection")
                        and row["status"] == "WAITING"
                        for row in locks
                    ):
                        break
                    Event().wait(0.02)
                else:
                    pytest.fail("Internal entry did not actually wait for the held Project")
                first = evidence["sql"][0]
                evidence["explain"] = [
                    dict(row)
                    for row in observer.exec_driver_sql(
                        "EXPLAIN " + first["statement"], first["parameters"]
                    ).mappings()
                ]
            finally:
                release_scoped.set()
            evidence["outcomes"] = [scoped.result(timeout=15), internal.result(timeout=15)]
    finally:
        release_scoped.set()
        event.remove(engine, "before_cursor_execute", observe)
        output = Path(__file__).resolve().parents[5] / ".runtime/workbench-acceptance"
        output.mkdir(parents=True, exist_ok=True)
        (output / f"task21-lock-{entry}-{uuid4().hex}.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
    expected = "image_version_conflict" if entry == "primary" else "image_group_changed"
    assert evidence["outcomes"] == ["withdrawn", expected], evidence


def test_list_metrics_include_actual_cursor_wait_time(db_session):
    project = new_workbench(db_session)
    episode = new_episode(db_session, project)
    engine = db_session.get_bind()
    metrics = Metrics(engine)
    try:
        with engine.connect() as connection:
            actual = connection.exec_driver_sql(
                "SELECT episodes.id, SLEEP(0.02) FROM episodes WHERE workspace_id=%s LIMIT 1",
                (project.active_workspace_id,),
            ).scalar()
    finally:
        event.remove(engine, "before_cursor_execute", metrics.start_cursor)
        event.remove(engine, "after_cursor_execute", metrics.capture_list_query)
    assert actual == episode.id
    assert getattr(metrics, "list_cursor_seconds", 0) >= 0.02, "SQL elapsed was not recorded"
