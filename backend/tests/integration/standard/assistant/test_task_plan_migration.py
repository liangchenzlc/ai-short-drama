"""Execute task-plan DDL against a populated disposable legacy schema."""

import json
from pathlib import Path

import pytest
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration
MIGRATION = Path(__file__).resolve().parents[5] / "docs/database/migrations/2026-11-13-task-plan"
OLD_CHECK = (
    "JSON_TYPE(selected_skills) = 'ARRAY' AND JSON_TYPE(effective_state) = 'OBJECT' "
    "AND JSON_TYPE(media_usage) = 'OBJECT'"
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
def legacy_task(migration_mysql_engine):
    with migration_mysql_engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE agent_tasks DROP CHECK ck_agent_tasks_objects, DROP COLUMN plan, "
            "ADD CONSTRAINT ck_agent_tasks_objects CHECK (" + OLD_CHECK + ")"
        )
        connection.exec_driver_sql(
            "INSERT INTO agent_conversations (id,owner_user_id,scope_version,title) "
            "VALUES (10,1,3,'preserved')"
        )
        connection.exec_driver_sql(
            "INSERT INTO agent_tasks (id,conversation_id,goal,plan_revision,row_version) "
            "VALUES (11,10,'preserved',7,9)"
        )
    return migration_mysql_engine


def test_task_plan_migration_preserves_rows_defaults_and_enforces_objects(legacy_task):
    with legacy_task.connect() as connection:
        with pytest.raises(DBAPIError, match="precheck"):
            execute_sql(connection, "001_add_task_plan.sql")
        execute_sql(connection, "000_precheck.sql")
        execute_sql(connection, "001_add_task_plan.sql")
        assert execute_sql(connection, "002_verify.sql")[-1][0]["status"] == "ready"
        row = (
            connection.exec_driver_sql(
                "SELECT goal,plan_revision,row_version,plan FROM agent_tasks WHERE id=11"
            )
            .mappings()
            .one()
        )
        assert (row["goal"], row["plan_revision"], row["row_version"]) == ("preserved", 7, 9)
        assert json.loads(row["plan"]) == {"steps": []}
        connection.exec_driver_sql(
            "INSERT INTO agent_tasks (id,conversation_id,goal) VALUES (12,10,'new default')"
        )
        assert json.loads(
            connection.exec_driver_sql("SELECT plan FROM agent_tasks WHERE id=12").scalar_one()
        ) == {"steps": []}
        for invalid in ("JSON_ARRAY()", "CAST('null' AS JSON)"):
            with pytest.raises(DBAPIError, match="ck_agent_tasks_objects"):
                connection.exec_driver_sql(
                    "UPDATE agent_tasks SET plan=" + invalid + " WHERE id=12"
                )
        with pytest.raises(DBAPIError, match="plan column"):
            execute_sql(connection, "000_precheck.sql")


def test_task_plan_precheck_rejects_mismatched_existing_constraint(legacy_task):
    with legacy_task.connect() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE agent_tasks DROP CHECK ck_agent_tasks_objects, "
            "ADD CONSTRAINT ck_agent_tasks_objects CHECK (JSON_TYPE(selected_skills)='ARRAY')"
        )
        with pytest.raises(DBAPIError, match="existing object constraint"):
            execute_sql(connection, "000_precheck.sql")
