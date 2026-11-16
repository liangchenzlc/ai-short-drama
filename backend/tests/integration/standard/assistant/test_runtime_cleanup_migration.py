"""Execute cleanup SQL only in disposable MySQL schemas, preserving settled history."""

import re
from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError

from short_drama.domain import AsyncTask
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.service.base import utcnow
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_workbench
from tests.unit.standard.assistant.test_creation_history_scope import assistant_history

pytestmark = pytest.mark.integration
MIGRATION = (
    Path(__file__).resolve().parents[5] / "docs/database/migrations/2026-11-13-runtime-cleanup"
)


def execute_sql(connection, filename):
    delimiter, pending, results = ";", "", []
    for line in (MIGRATION / filename).read_text(encoding="utf-8").splitlines():
        if line.startswith("DELIMITER "):
            delimiter = line.split()[1]
            continue
        if line.lstrip().startswith("--"):
            continue
        pending += line + "\n"
        if pending.rstrip().endswith(delimiter):
            statement = pending.rstrip()[: -len(delimiter)].strip()
            pending = ""
            if statement:
                result = connection.exec_driver_sql(statement)
                if result.returns_rows:
                    results.append(result.mappings().all())
    assert not pending.strip()
    return results


@pytest.fixture
def legacy_association(migration_mysql_engine):
    engine = migration_mysql_engine
    with engine.begin() as connection:
        assert re.fullmatch(
            r"short_drama_[a-f0-9]{32}_test", connection.scalar(text("SELECT DATABASE()"))
        )
        connection.exec_driver_sql(
            "ALTER TABLE agent_tool_calls ADD COLUMN generation_task_id BIGINT UNSIGNED NULL, "
            "ADD CONSTRAINT fk_agent_tool_calls_generation FOREIGN KEY (generation_task_id) "
            "REFERENCES async_tasks(id) ON DELETE RESTRICT ON UPDATE RESTRICT, "
            "ADD UNIQUE KEY uk_agent_tool_calls_generation (generation_task_id)"
        )
    with session_factory(engine)() as session:
        project = new_workbench(session)
        history = assistant_history(session, project, workspace_id=project.active_workspace_id)
        with session.begin():
            now = utcnow()
            session.add(
                AsyncTask(
                    id=21,
                    project_id=project.id,
                    initiated_by=1,
                    service_type="text",
                    status="succeeded",
                    idempotency_key="settled-legacy",
                    request_hash="d" * 64,
                    created_at=now,
                    updated_at=now,
                    finished_at=now,
                )
            )
            session.flush()
            call = session.get(AgentToolCall, history.call.id)
            call.status, call.result = "succeeded", {"settled": True, "original": "preserved"}
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE agent_tool_calls SET generation_task_id=21 WHERE id=16"
            )
    return engine


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE agent_tool_calls SET status='waiting_generation' WHERE id=16",
        "UPDATE agent_tool_calls SET result=JSON_OBJECT('settled',false) WHERE id=16",
        "UPDATE agent_tool_calls SET result=NULL WHERE id=16",
        "UPDATE async_tasks SET status='running',finished_at=NULL WHERE id=21",
    ],
)
def test_cleanup_precheck_blocks_unsettled_associations(legacy_association, mutation):
    with legacy_association.begin() as connection:
        connection.exec_driver_sql(mutation)
        with pytest.raises(DBAPIError, match="unsettled legacy associations"):
            execute_sql(connection, "000_precheck.sql")
        assert "generation_task_id" in {
            c["name"] for c in inspect(connection).get_columns("agent_tool_calls")
        }


@pytest.mark.parametrize(
    "statements",
    [
        (
            "ALTER TABLE agent_tool_calls DROP FOREIGN KEY fk_agent_tool_calls_generation",
            "ALTER TABLE agent_tool_calls ADD CONSTRAINT fk_agent_tool_calls_generation "
            "FOREIGN KEY(generation_task_id) REFERENCES async_tasks(id) "
            "ON DELETE CASCADE ON UPDATE RESTRICT",
        ),
        (
            "ALTER TABLE agent_tool_calls ADD KEY cleanup_fk_support(generation_task_id), "
            "DROP INDEX uk_agent_tool_calls_generation, "
            "ADD KEY uk_agent_tool_calls_generation(generation_task_id)",
        ),
        (
            "ALTER TABLE agent_tool_calls DROP FOREIGN KEY fk_agent_tool_calls_generation",
            "ALTER TABLE agent_tool_calls MODIFY generation_task_id BIGINT UNSIGNED NOT NULL",
            "ALTER TABLE agent_tool_calls ADD CONSTRAINT fk_agent_tool_calls_generation "
            "FOREIGN KEY(generation_task_id) REFERENCES async_tasks(id) "
            "ON DELETE RESTRICT ON UPDATE RESTRICT",
        ),
    ],
)
def test_cleanup_precheck_rejects_wrong_schema(legacy_association, statements):
    with legacy_association.begin() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)
        with pytest.raises(DBAPIError, match="legacy association schema mismatch"):
            execute_sql(connection, "000_precheck.sql")


def test_cleanup_drops_only_legacy_link_and_preserves_settled_receipts(legacy_association):
    with legacy_association.begin() as connection:
        execute_sql(connection, "000_precheck.sql")
        rows = connection.exec_driver_sql(
            "SELECT id,generation_task_id FROM runtime_cleanup_settled"
        ).all()
        assert rows == [(16, 21)]
        execute_sql(connection, "001_drop_native_settlement.sql")
        assert execute_sql(connection, "002_verify.sql")[-1][0]["status"] == "ready"
        assert "generation_task_id" not in {
            c["name"] for c in inspect(connection).get_columns("agent_tool_calls")
        }
        assert (
            connection.exec_driver_sql(
                "SELECT result->>'$.original' FROM agent_tool_calls WHERE id=16"
            ).scalar_one()
            == "preserved"
        )
        assert (
            connection.exec_driver_sql("SELECT status FROM async_tasks WHERE id=21").scalar_one()
            == "succeeded"
        )
        assert "generation_task_id" in {
            c["name"] for c in inspect(connection).get_columns("agent_media_requests")
        }
        assert "generation_task_id" in {
            c["name"] for c in inspect(connection).get_columns("agent_artifacts")
        }
