"""Real MySQL only; each run owns a new, disposable database."""

import os
import re
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from short_drama.db.session import AppSession, configure_mysql


def isolated_mysql_database(*, schema_path=None):
    configured = os.environ.get("TEST_DATABASE_URL")
    if not configured:
        pytest.skip("TEST_DATABASE_URL is absent; real MySQL integration tests skipped")
    url = make_url(configured)
    if url.drivername != "mysql+pymysql" or not (url.database or "").endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must use mysql+pymysql and a database ending in _test")
    database = f"short_drama_{uuid4().hex}_test"
    assert re.fullmatch(r"short_drama_[a-f0-9]{32}_test", database)
    server = create_engine(
        url.set(database=""),
        isolation_level="AUTOCOMMIT",
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    created = False
    engine = None
    try:
        try:
            with server.connect() as connection:
                connection.exec_driver_sql(
                    f"CREATE DATABASE `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
                )
                created = True
        except Exception:
            pytest.fail(
                "MySQL is unavailable or cannot create an isolated test database", pytrace=False
            )
        engine = configure_mysql(
            create_engine(
                url.set(database=database),
                pool_pre_ping=True,
                hide_parameters=True,
            )
        )
        sql_path = schema_path or next(
            (Path(__file__).resolve().parents[3] / "docs").rglob("schema.mysql8.sql")
        )
        # This canonical DDL has no semicolons in quoted values or multiline comments.
        source = re.sub(r"(?m)^\s*--.*$", "", sql_path.read_text(encoding="utf-8"))
        with engine.begin() as connection:
            for statement in source.split(";"):
                if statement.strip():
                    connection.execute(text(statement))
        yield engine
    finally:
        if engine is not None:
            engine.dispose()
        if created:
            with server.connect() as connection:
                connection.exec_driver_sql(f"DROP DATABASE `{database}`")
        server.dispose()


@pytest.fixture(scope="session")
def mysql_engine():
    yield from isolated_mysql_database()


@pytest.fixture
def migration_mysql_engine():
    """Keep exact schema comparisons independent of earlier DDL-mutating tests."""
    from short_drama.domain.identity.accounts.user import User
    from short_drama.service.base import utcnow

    with closing(isolated_mysql_database()) as databases:
        engine = next(databases)
        with engine.begin() as connection:
            connection.execute(
                User.__table__.insert().values(
                    id=1,
                    username="legacy_migration_fixture",
                    display_name="Legacy migration fixture",
                    email="migration@example.test",
                    password_hash="test-only",
                    status="active",
                    email_verified_at=utcnow(),
                    created_at=utcnow(),
                )
            )
        yield engine


@pytest.fixture
def db_session(mysql_engine):
    from short_drama.domain.base import Base
    from tests.support.integration.identity import actor

    with AppSession(mysql_engine, expire_on_commit=False, autoflush=False) as session:
        from short_drama.domain.identity.accounts.user import User
        from short_drama.service.base import utcnow

        with session.begin():
            session.add(
                User(
                    id=1,
                    username="legacy_fixture",
                    display_name="Legacy fixture",
                    email="legacy@example.test",
                    password_hash="test-only",
                    status="active",
                    email_verified_at=utcnow(),
                    created_at=utcnow(),
                )
            )
        session.info["actor"] = actor()
        yield session
    with mysql_engine.begin() as connection:
        # Disposable test database only: release the cycle before deleting any table.
        assets = Base.metadata.tables["assets"]
        connection.execute(assets.update().values(current_version_id=None))
        projects = Base.metadata.tables["projects"]
        connection.execute(projects.update().values(active_workspace_id=None))
        conversations = Base.metadata.tables["agent_conversations"]
        connection.execute(conversations.update().values(active_summary_id=None))
        summaries = Base.metadata.tables["agent_conversation_summaries"]
        connection.execute(summaries.update().values(base_summary_id=None))
        scopes = Base.metadata.tables["agent_execution_scopes"]
        # Child calls reference their scope, which itself references the parent's call.
        # Remove child execution dependants before releasing this real FK cycle.
        for name in (
            "agent_artifacts",
            "agent_batch_undos",
            "agent_media_requests",
            "agent_operations",
        ):
            connection.execute(Base.metadata.tables[name].delete())
        child_scopes = select(scopes.c.id).where(scopes.c.parent_scope_id.is_not(None))
        for name in ("agent_tool_calls", "agent_turns"):
            table = Base.metadata.tables[name]
            connection.execute(table.delete().where(table.c.scope_id.in_(child_scopes)))
        connection.execute(scopes.delete().where(scopes.c.parent_scope_id.is_not(None)))
        for table in reversed(Base.metadata.sorted_tables):
            if table.name == "async_tasks":
                # MySQL checks RESTRICT per row, including rows deleted in this statement.
                # Break only the nullable retry chain inside this disposable test database.
                connection.execute(table.update().values(retry_of_id=None))
            if table.name == "canvas_nodes":
                connection.execute(table.update().values(parent_node_key=None))
            connection.execute(table.delete())


@pytest.fixture
def mysql_version(mysql_engine):
    with mysql_engine.connect() as connection:
        return connection.scalar(text("SELECT VERSION()"))
