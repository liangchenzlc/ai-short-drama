"""Measure the real workbench HTTP/transaction path in a new disposable MySQL schema.

Run from backend/, with the same TEST_DATABASE_URL/server configuration as run_integration.py.
The integration isolator owns CREATE/DROP; this script never connects to the application schema.
"""

import argparse
import json
import os
import platform
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread
from time import perf_counter
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import uvicorn
from sqlalchemy import event, func, select, text

from short_drama.core.config import Settings
from short_drama.core.identity import token_hash
from short_drama.core.time import utcnow
from short_drama.domain import Episode, EpisodeScriptRevision
from short_drama.domain.identity.accounts.user import User, UserSession
from short_drama.main import create_app
from tests.integration.conftest import isolated_mysql_database
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench

OPERATION = ContextVar("workbench_measurement", default="")
EPISODE_COUNT = 200
HTTP_TIMEOUT_SECONDS = 15


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True, choices=("rename", "list", "all"))
    args = parser.parse_args()
    if not os.environ.get("TEST_DATABASE_URL"):
        os.environ["TEST_DATABASE_URL"] = (
            Settings()
            .database_url.set(database="short_drama_test")
            .render_as_string(hide_password=False)
        )
    with closing(isolated_mysql_database()) as databases:
        engine = next(databases)
        factory = session_factory(engine)
        sample = seed(factory, args.scenario)
        with engine.connect() as connection:
            environment = {
                "mysql": connection.scalar(text("SELECT VERSION()")),
                "database": engine.url.database,
                "python": platform.python_version(),
                "platform": platform.platform(),
                "mysql_variables": dict(
                    connection.execute(
                        text(
                            "SHOW VARIABLES WHERE Variable_name IN "
                            "('innodb_buffer_pool_size','innodb_flush_log_at_trx_commit',"
                            "'innodb_redo_log_capacity','max_allowed_packet')"
                        )
                    ).all()
                ),
            }
        metrics = Metrics(engine, factory)
        result = {
            "scenario": args.scenario,
            "measured_at": utcnow().isoformat(),
            "environment": environment,
            "scope": (
                "loopback TCP/Uvicorn -> real auth/CSRF/API/Service/DAO -> isolated MySQL;"
                " lifespan off, no proxy/TLS/media"
            ),
            "product_http_timeout_seconds": HTTP_TIMEOUT_SECONDS,
            "measurement_client_timeout_seconds": 300,
            "sample": sample["metadata"],
        }
        scenarios = ("rename", "list") if args.scenario == "all" else (args.scenario,)
        try:
            with live_http(factory) as origin:
                if "rename" in scenarios:
                    result["rename"] = measure_rename(origin, engine, sample, metrics)
                if "list" in scenarios:
                    result["list"] = measure_list(origin, engine, sample, metrics)
        finally:
            # Failed HTTP/SQL and measurement bugs must still leave the observed evidence.
            result["operations"] = metrics.operations
            failure = sys.exc_info()[0]
            result["passed"] = failure is None and all(
                result.get(key, {}).get("passed", False) for key in scenarios
            )
            if failure is not None:
                result["measurement_error"] = failure.__name__
            write_result(result)
    return 0 if result["passed"] else 1


def write_result(result):
    output = Path(__file__).resolve().parents[2] / ".runtime" / "workbench-acceptance"
    output.mkdir(parents=True, exist_ok=True)
    path = (
        output / f"workbench-{utcnow():%Y%m%dT%H%M%S}-{result['scenario']}-{uuid4().hex[:8]}.json"
    )
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "result": str(path),
                "passed": result["passed"],
                "measurements": {key: result[key] for key in ("rename", "list") if key in result},
            },
            ensure_ascii=False,
            indent=2,
        ),
        flush=True,
    )


def seed(factory, scenario):
    started = perf_counter()
    with factory.begin() as session:
        now = utcnow()
        session.add(
            User(
                id=1,
                username="workbench_measurement",
                display_name="Workbench measurement",
                email="workbench@example.test",
                password_hash="test-only",
                status="active",
                email_verified_at=now,
                created_at=now,
            )
        )
        session.add(
            UserSession(
                id=2,
                user_id=1,
                token_hash=token_hash("measurement-cookie"),
                csrf_hash=token_hash("measurement-csrf"),
                expires_at=now + timedelta(days=1),
                created_at=now,
            )
        )
    old_name, new_name = "林晚", "林晓"
    paragraph = "林晚走进雨中的车站。灯光映着远处的街道，脚步声慢慢消失。\n"
    script = paragraph * (1024**2 // len(paragraph.encode("utf-8")))
    outline = "林晚沿着车站寻找旧日的线索。"
    if scenario in {"list", "all"}:
        outline *= 1024**2 // len(outline.encode("utf-8"))
    with factory() as session:
        project = new_workbench(session)
        subject = new_subject(session, project, name=old_name, kind="character")
        same = new_subject(session, project, name="同时保存", kind="prop")
        for position in range(1, EPISODE_COUNT + 1):
            new_episode(session, project, title=f"第 {position} 集", script=script, outline=outline)
            if position % 50 == 0:
                print(f"Seeded {position}/{EPISODE_COUNT} episodes", flush=True)
        other_project = new_workbench(session)
        other = new_subject(session, other_project, name="独立保存", kind="prop")
    return {
        "project": project,
        "subject": subject,
        "same": same,
        "other_project": other_project,
        "other": other,
        "old_name": old_name,
        "new_name": new_name,
        "metadata": {
            "episode_count": EPISODE_COUNT,
            "script_bytes_per_episode": len(script.encode("utf-8")),
            "outline_bytes_per_episode": len(outline.encode("utf-8")),
            "old_name_utf8_bytes": len(old_name.encode("utf-8")),
            "new_name_utf8_bytes": len(new_name.encode("utf-8")),
            "seed_seconds": perf_counter() - started,
        },
    }


@contextmanager
def live_http(factory):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        app = create_app(
            Settings(_env_file=None, auth_enabled=True, agent_enabled=False, public_origin=origin)
        )
        app.state.session_factory, app.state.storage = factory, None

        @app.middleware("http")
        async def measurement_context(request, call_next):
            token = OPERATION.set(request.headers.get("X-Workbench-Measurement", ""))
            try:
                return await call_next(request)
            finally:
                OPERATION.reset(token)

        server = uvicorn.Server(
            uvicorn.Config(app, lifespan="off", access_log=False, log_level="error")
        )
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        deadline = perf_counter() + 10
        while not server.started and perf_counter() < deadline:
            Event().wait(0.01)
        if not server.started:
            raise RuntimeError("Measurement HTTP server did not start")
        try:
            yield origin
        finally:
            server.should_exit = True
            worker.join(timeout=10)


def request(origin, operation, method, path, body=None):
    with httpx.Client(base_url=origin, timeout=300, trust_env=False) as client:
        client.cookies.set("sd_session", "measurement-cookie")
        headers = {
            "Origin": origin,
            "X-CSRF-Token": "measurement-csrf",
            "X-Workbench-Measurement": operation,
        }
        started = perf_counter()
        response = client.request(method, path, json=body, headers=headers)
        seconds = perf_counter() - started
    print(
        json.dumps(
            {"operation": operation, "http_status": response.status_code, "http_seconds": seconds}
        ),
        flush=True,
    )
    return response, seconds


def subject_path(project, subject):
    root = f"/api/v1/projects/{project.id}/workspaces/{project.active_workspace_id}"
    return f"{root}/subjects/{subject.id}"


def measure_rename(origin, engine, sample, metrics):
    project, subject = sample["project"], sample["subject"]
    with ThreadPoolExecutor(max_workers=3) as workers:
        rename = workers.submit(
            request,
            origin,
            "rename",
            "PATCH",
            subject_path(project, subject),
            {
                "row_version": "1",
                "name": sample["new_name"],
                "rename_mode": "replace_script_mentions",
            },
        )
        if not metrics.rename_locked.wait(timeout=15):
            rename.result(timeout=300)
            raise RuntimeError("Rename did not acquire its project lock")
        same = workers.submit(
            request,
            origin,
            "same_project_save",
            "PATCH",
            subject_path(project, sample["same"]),
            {
                "row_version": "1",
                "summary": "同时保存成功",
            },
        )
        other = workers.submit(
            request,
            origin,
            "other_project_save",
            "PATCH",
            subject_path(sample["other_project"], sample["other"]),
            {
                "row_version": "1",
                "summary": "独立保存成功",
            },
        )
        lock_evidence = []
        deadline = perf_counter() + 15
        with engine.connect() as connection:
            while not rename.done() and perf_counter() < deadline:
                rows = (
                    connection.execute(
                        text(
                            "SELECT l.OBJECT_NAME,l.LOCK_DATA,l.LOCK_MODE,"
                            "w.REQUESTING_ENGINE_TRANSACTION_ID,w.BLOCKING_ENGINE_TRANSACTION_ID "
                            "FROM performance_schema.data_lock_waits AS w "
                            "JOIN performance_schema.data_locks AS l "
                            "ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID "
                            "WHERE l.OBJECT_SCHEMA=DATABASE() AND l.OBJECT_NAME='projects'"
                        )
                    )
                    .mappings()
                    .all()
                )
                if rows:
                    lock_evidence = [dict(row) for row in rows]
                    break
                Event().wait(0.01)
        response, http_seconds = rename.result(timeout=300)
        same_response, same_seconds = same.result(timeout=300)
        other_response, other_seconds = other.result(timeout=300)
    with engine.connect() as connection:
        episodes = (
            connection.execute(
                select(
                    func.count(Episode.id).label("count"),
                    func.sum(func.octet_length(Episode.script)).label("script_bytes"),
                    func.min(Episode.row_version).label("minimum_row_version"),
                    func.max(Episode.row_version).label("maximum_row_version"),
                ).where(Episode.workspace_id == project.active_workspace_id)
            )
            .mappings()
            .one()
        )
        revisions = (
            connection.execute(
                select(
                    func.count(EpisodeScriptRevision.id).label("count"),
                    func.sum(func.octet_length(EpisodeScriptRevision.before_content)).label(
                        "before_bytes"
                    ),
                    func.sum(func.octet_length(EpisodeScriptRevision.after_content)).label(
                        "after_bytes"
                    ),
                )
                .join(Episode, Episode.id == EpisodeScriptRevision.episode_id)
                .where(Episode.workspace_id == project.active_workspace_id)
            )
            .mappings()
            .one()
        )
        old_matches = connection.scalar(
            select(func.count(Episode.id)).where(
                Episode.workspace_id == project.active_workspace_id,
                func.instr(Episode.script, sample["old_name"]) > 0,
            )
        )
    bytes_and_versions = {key: int(value or 0) for key, value in episodes.items()} | {
        f"revision_{key}": int(value or 0) for key, value in revisions.items()
    }
    correct = (
        episodes["count"] == revisions["count"] == EPISODE_COUNT
        and old_matches == 0
        and episodes["minimum_row_version"] == episodes["maximum_row_version"] == 2
    )
    independent = (
        metrics.operations["other_project_save"]["transaction_ended_at"]
        < metrics.operations["rename"]["transaction_ended_at"]
    )
    return {
        "http_seconds": http_seconds,
        "http_status": response.status_code,
        "error_code": response.json().get("error", {}).get("code"),
        "same_project_save_http_seconds": same_seconds,
        "same_project_project_lock_seconds": metrics.operations["same_project_save"][
            "project_lock_seconds"
        ],
        "other_project_save_http_seconds": other_seconds,
        "other_project_committed_before_rename": independent,
        "same_project_save_http_status": same_response.status_code,
        "same_project_save_error_code": same_response.json().get("error", {}).get("code"),
        "same_project_save_row_version": same_response.json().get("row_version"),
        "other_project_save_http_status": other_response.status_code,
        "other_project_save_error_code": other_response.json().get("error", {}).get("code"),
        "other_project_save_row_version": other_response.json().get("row_version"),
        "lock_wait_evidence": lock_evidence,
        "bytes_and_versions": bytes_and_versions,
        "correct": correct,
        "passed": bool(
            correct
            and independent
            and lock_evidence
            and http_seconds < HTTP_TIMEOUT_SECONDS
            and response.status_code
            == same_response.status_code
            == other_response.status_code
            == 200
        ),
    }


def measure_list(origin, engine, sample, metrics):
    project = sample["project"]
    path = (
        f"/api/v1/projects/{project.id}/workspaces/{project.active_workspace_id}/episodes?limit=100"
    )
    response, seconds = request(origin, "list", "GET", path)
    statement, parameters = metrics.list_query
    with engine.connect() as connection:
        explain = [
            dict(row)
            for row in connection.exec_driver_sql("EXPLAIN " + statement, parameters).mappings()
        ]
    items = response.json()["items"]
    correct = len(items) == 100 and all(
        "script" not in item and "outline" not in item and len(item["outline_excerpt"]) <= 120
        for item in items
    )
    return {
        "http_seconds": seconds,
        "uncompressed_json_bytes": len(response.content),
        "item_count": len(items),
        "explain": explain,
        "passed": correct and len(response.content) <= 256 * 1024,
    }


class Metrics:
    def __init__(self, engine, factory):
        self.operations = {}
        self.rename_locked = Event()
        self.list_query = None
        event.listen(factory, "after_transaction_create", self.transaction_started)
        event.listen(factory, "after_transaction_end", self.transaction_ended)
        event.listen(engine, "before_cursor_execute", self.sql_started)
        event.listen(engine, "after_cursor_execute", self.sql_ended)
        event.listen(engine, "handle_error", self.sql_failed)

    def transaction_started(self, session, transaction):
        operation = OPERATION.get()
        if operation and transaction.parent is None and session.info.get("request_project"):
            self.operations.setdefault(operation, {})["transaction_started_at"] = perf_counter()

    def transaction_ended(self, session, transaction):
        operation = OPERATION.get()
        if operation and transaction.parent is None and session.info.get("request_project"):
            metrics = self.operations[operation]
            metrics["transaction_ended_at"] = perf_counter()
            metrics["transaction_seconds"] = (
                metrics["transaction_ended_at"] - metrics["transaction_started_at"]
            )

    def sql_started(self, _connection, _cursor, _statement, _parameters, context, _many):
        context.measurement_started_at = perf_counter()

    def sql_ended(self, _connection, _cursor, statement, parameters, context, _many):
        self.record_sql(statement, parameters, context, failed=False)

    def sql_failed(self, exception):
        self.record_sql(
            exception.statement, exception.parameters, exception.execution_context, failed=True
        )

    def record_sql(self, statement, parameters, context, *, failed):
        operation = OPERATION.get()
        if not operation:
            return
        seconds = perf_counter() - context.measurement_started_at
        metrics = self.operations.setdefault(operation, {})
        kind = statement.split()[0].lower()
        table = next(
            (
                name
                for name in ("episode_script_revisions", "episodes", "subjects", "projects")
                if statement.lower().startswith(
                    (f"insert into {name} ", f"update {name} ", f"select {name}.")
                )
            ),
            "other",
        )
        query = metrics.setdefault("sql", {}).setdefault(
            f"{kind}_{table}", {"count": 0, "seconds": 0, "failed_count": 0}
        )
        query["count"] += 1
        query["seconds"] += seconds
        query["failed_count"] += int(failed)
        if "FOR UPDATE" in statement and statement.startswith("SELECT projects."):
            metrics.setdefault("project_lock_seconds", seconds)
            metrics.setdefault("project_lock_acquired", not failed)
            if operation == "rename" and not failed:
                self.rename_locked.set()
        if operation == "list" and statement.startswith("SELECT episodes.id,"):
            self.list_query = statement, parameters


if __name__ == "__main__":
    raise SystemExit(main())
