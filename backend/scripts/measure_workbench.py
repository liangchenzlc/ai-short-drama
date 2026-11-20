"""Measure the real workbench HTTP/transaction path in a new disposable MySQL schema.

Run from backend/, with the same TEST_DATABASE_URL/server configuration as run_integration.py.
The integration isolator owns CREATE/DROP; this script never connects to the application schema.
"""

import argparse
import hashlib
import json
import os
import platform
import socket
import sys
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread
from time import perf_counter
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import uvicorn
from sqlalchemy import event, text

from short_drama.core.config import Settings
from short_drama.core.identity import token_hash
from short_drama.core.time import utcnow
from short_drama.domain.identity.accounts.user import User, UserSession
from short_drama.main import create_app
from short_drama.service.creation.subjects.subject import SubjectService
from tests.integration.conftest import isolated_mysql_database
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_episode, new_subject, new_workbench

EPISODE_COUNT = 200
HTTP_TIMEOUT_SECONDS = 15


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True, choices=("list",))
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
        sample = seed(factory)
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
        metrics = Metrics(engine)
        result = {
            "scenario": args.scenario,
            "measured_at": utcnow().isoformat(),
            "environment": environment,
            "scope": (
                "loopback TCP/Uvicorn -> real auth/API/Service/DAO -> isolated MySQL;"
                " lifespan off, no proxy/TLS/media"
            ),
            "product_http_timeout_seconds": HTTP_TIMEOUT_SECONDS,
            "measurement_client_timeout_seconds": HTTP_TIMEOUT_SECONDS,
            "sample": sample["metadata"],
        }
        try:
            with live_http(factory, metrics) as origin:
                result["list"] = measure_list(origin, engine, sample, metrics)
            result["name_only_rename"] = measure_name_only_rename(factory, engine, sample)
        finally:
            # Failed HTTP/SQL and measurement bugs must still leave the observed evidence.
            failure = sys.exc_info()[0]
            result["passed"] = (
                failure is None
                and result.get("list", {}).get("passed", False)
                and result.get("name_only_rename", {}).get("passed", False)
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
                "measurements": {"list": result.get("list")},
            },
            ensure_ascii=False,
            indent=2,
        ),
        flush=True,
    )


def seed(factory):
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
    paragraph = "林晚走进雨中的车站。灯光映着远处的街道，脚步声慢慢消失。\n"
    script = paragraph * (1024**2 // len(paragraph.encode("utf-8")))
    outline = "林晚沿着车站寻找旧日的线索。"
    outline *= 1024**2 // len(outline.encode("utf-8"))
    with factory() as session:
        project = new_workbench(session)
        subject = new_subject(session, project, kind="character", name="林晚")
        for position in range(1, EPISODE_COUNT + 1):
            new_episode(session, project, title=f"第 {position} 集", script=script, outline=outline)
            if position % 50 == 0:
                print(f"Seeded {position}/{EPISODE_COUNT} episodes", flush=True)
    return {
        "project": project,
        "subject": subject,
        "metadata": {
            "episode_count": EPISODE_COUNT,
            "script_bytes_per_episode": len(script.encode("utf-8")),
            "outline_bytes_per_episode": len(outline.encode("utf-8")),
            "seed_seconds": perf_counter() - started,
        },
    }


@contextmanager
def live_http(factory, metrics):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        app = create_app(
            Settings(_env_file=None, auth_enabled=True, agent_enabled=False, public_origin=origin)
        )
        app.state.session_factory, app.state.storage = factory, None

        async def timed_app(scope, receive, send):
            started = perf_counter()
            try:
                await app(scope, receive, send)
            finally:
                if scope["type"] == "http":
                    metrics.server_seconds = perf_counter() - started

        server = uvicorn.Server(
            uvicorn.Config(timed_app, lifespan="off", access_log=False, log_level="error")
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


def request(origin, path):
    with httpx.Client(base_url=origin, timeout=HTTP_TIMEOUT_SECONDS, trust_env=False) as client:
        client.cookies.set("sd_session", "measurement-cookie")
        headers = {
            "Origin": origin,
            "X-CSRF-Token": "measurement-csrf",
        }
        started = perf_counter()
        response = client.get(path, headers=headers)
        seconds = perf_counter() - started
    print(
        json.dumps(
            {"operation": "list", "http_status": response.status_code, "http_seconds": seconds}
        ),
        flush=True,
    )
    return response, seconds


def measure_list(origin, engine, sample, metrics):
    project = sample["project"]
    path = (
        f"/api/v1/projects/{project.id}/workspaces/{project.active_workspace_id}/episodes?limit=100"
    )
    response, seconds = request(origin, path)
    statement, parameters = metrics.list_query
    request_cursor_seconds = metrics.cursor_seconds
    with engine.connect() as connection:
        explain = [
            dict(row)
            for row in connection.exec_driver_sql("EXPLAIN " + statement, parameters).mappings()
        ]
    page = response.json()
    items = page["items"]
    correct = (
        page["total"] == EPISODE_COUNT
        and len(items) == min(100, EPISODE_COUNT)
        and all(
            "script" not in item and "outline" not in item and len(item["outline_excerpt"]) <= 120
            for item in items
        )
    )
    return {
        "http_seconds": seconds,
        "server_seconds": metrics.server_seconds,
        "request_cursor_seconds": request_cursor_seconds,
        "list_cursor_seconds": metrics.list_cursor_seconds,
        "server_non_cursor_seconds": metrics.server_seconds - request_cursor_seconds,
        "timing_boundaries": {
            "http": "Client GET through complete response body over loopback TCP",
            "server": "ASGI request entry through final response body/app completion",
            "cursor": (
                "DBAPI cursor.execute wall including waits, driver and transport; "
                "excludes later fetch/ORM"
            ),
            "non_cursor": "Server wall minus request cursor wall; not application CPU time",
        },
        "http_status": response.status_code,
        "uncompressed_json_bytes": len(response.content),
        "item_count": len(items),
        "explain": explain,
        "passed": correct and len(response.content) <= 256 * 1024,
    }


def measure_name_only_rename(factory, engine, sample):
    project, subject = sample["project"], sample["subject"]

    def snapshot():
        with engine.connect() as connection:
            episodes = connection.execute(
                text(
                    "SELECT id,SHA2(script,256),SHA2(outline,256),row_version FROM episodes "
                    "WHERE workspace_id=:workspace ORDER BY id"
                ),
                {"workspace": project.active_workspace_id},
            ).all()
            revisions = connection.exec_driver_sql(
                "SELECT * FROM episode_script_revisions ORDER BY id"
            ).all()
        return episodes, revisions

    before = snapshot()
    started = perf_counter()
    with factory() as session:
        renamed = SubjectService(session).patch(
            project.id,
            project.active_workspace_id,
            subject.id,
            {"row_version": subject.row_version, "name": "林晚新名"},
        )
    seconds = perf_counter() - started
    after = snapshot()
    return {
        "seconds": seconds,
        "episode_count": len(before[0]),
        "episode_content_and_versions_sha256": hashlib.sha256(repr(before[0]).encode()).hexdigest(),
        "revision_count_before": len(before[1]),
        "revision_count_after": len(after[1]),
        "passed": renamed.name == "林晚新名"
        and before == after
        and len(before[0]) == EPISODE_COUNT,
    }


class Metrics:
    def __init__(self, engine):
        self.list_query = None
        self.list_cursor_seconds = 0
        self.cursor_seconds = 0
        self.server_seconds = None
        event.listen(engine, "before_cursor_execute", self.start_cursor)
        event.listen(engine, "after_cursor_execute", self.capture_list_query)

    def start_cursor(self, _connection, _cursor, _statement, _parameters, context, _many):
        context.workbench_started = perf_counter()

    def capture_list_query(self, _connection, _cursor, statement, parameters, context, _many):
        seconds = perf_counter() - context.workbench_started
        self.cursor_seconds += seconds
        if statement.startswith("SELECT episodes.id,"):
            self.list_query = statement, parameters
            self.list_cursor_seconds = seconds


if __name__ == "__main__":
    raise SystemExit(main())
