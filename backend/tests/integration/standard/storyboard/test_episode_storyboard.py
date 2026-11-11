from pathlib import Path

import pytest
from sqlalchemy import inspect, text

from tests.unit.standard.storyboard.test_episode_storyboard import (
    exercise_assistant_episode_ordering,
    exercise_episode_crud,
    exercise_local_result,
)

pytestmark = pytest.mark.integration


def test_incremental_episode_migration_preserves_existing_shots(migration_mysql_engine):
    from tests.integration.shared.creation.test_production_workflow_migration import (
        contract_snapshot,
        mysql_statements,
    )

    migration = (
        Path(__file__).resolve().parents[5]
        / "docs/database/migrations/2026-11-11-storyboard-episodes"
        / "001-storyboard-episodes.sql"
    )
    with migration_mysql_engine.connect() as connection:
        canonical = contract_snapshot(connection)
        connection.exec_driver_sql(
            "INSERT INTO projects (id,owner_user_id,name) VALUES (9101,1,'episode migration')"
        )
        connection.exec_driver_sql(
            "INSERT INTO shot_scripts (id,project_id,position,script,row_version) "
            "VALUES (9103,9101,1,'legacy episode',7)"
        )
        connection.commit()
        connection.exec_driver_sql(
            "ALTER TABLE shot_scripts DROP CHECK ck_shot_scripts_episode_number, "
            "DROP INDEX uk_shots_creation_active_position, "
            "DROP INDEX idx_shots_creation_deleted_position, DROP COLUMN episode_number, "
            "ADD UNIQUE KEY uk_shots_creation_active_position (project_id,active_position), "
            "ADD INDEX idx_shots_creation_deleted_position (project_id,deleted_at,position,id)"
        )
        connection.exec_driver_sql(
            "ALTER TABLE script_shot_records MODIFY COLUMN script_id BIGINT UNSIGNED NOT NULL"
        )
        connection.exec_driver_sql(
            "ALTER TABLE shot_scripts DROP CHECK ck_shot_scripts_duration_ms, "
            "ADD CONSTRAINT ck_shot_scripts_duration_ms CHECK (duration_ms BETWEEN 1000 AND 10000)"
        )
        before = dict(
            connection.execute(text("SELECT * FROM shot_scripts WHERE id=9103")).mappings().one()
        )
        for path in sorted(migration.parent.glob("*.sql")):
            for statement in mysql_statements(path):
                connection.exec_driver_sql(statement)
        after = dict(
            connection.execute(text("SELECT * FROM shot_scripts WHERE id=9103")).mappings().one()
        )
        assert {key: after[key] for key in before} == before
        assert after["episode_number"] == 1
        assert contract_snapshot(connection) == canonical


@pytest.mark.parametrize("first_episode_count", [0, 1])
@pytest.mark.parametrize("operation", ["delete", "reorder", "undo"])
def test_assistant_second_episode_ordering_on_mysql(db_session, first_episode_count, operation):
    exercise_assistant_episode_ordering(db_session, first_episode_count, operation)


def test_episode_crud_uses_real_mysql_constraints(db_session):
    exercise_episode_crud(db_session)


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_local_snapshot_apply_stays_in_its_episode_on_mysql(db_session, mode):
    exercise_local_result(db_session, mode)


def test_episode_schema_has_scoped_order_and_nullable_snapshot_source(mysql_engine):
    inspector = inspect(mysql_engine)
    columns = {column["name"]: column for column in inspector.get_columns("shot_scripts")}
    assert columns["episode_number"]["nullable"] is False
    indexes = {index["name"]: index for index in inspector.get_indexes("shot_scripts")}
    assert indexes["uk_shots_creation_active_position"]["column_names"] == [
        "project_id",
        "episode_number",
        "active_position",
    ]
    records = {column["name"]: column for column in inspector.get_columns("script_shot_records")}
    assert records["script_id"]["nullable"] is True
    with mysql_engine.connect() as connection:
        assert (
            connection.scalar(
                text("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()")
            )
            == 121
        )
