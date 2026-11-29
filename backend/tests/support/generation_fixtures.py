import json
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    Integer,
    LargeBinary,
    MetaData,
    String,
    create_engine,
    event,
    text,
)
from sqlalchemy.orm import Session

from short_drama.domain import AIModelConfig, AIProviderConnection, Base
from tests.support.integration.identity import actor


def generation_session(**engine_options):
    """Local behavior fixture; MySQL constraint/concurrency tests stay integration tests."""
    import short_drama.db.access as access  # noqa: F401

    engine = create_engine("sqlite://", **engine_options)

    def sqlite_functions(db, _):
        db.create_function("CHAR_LENGTH", 1, len)
        db.create_function("OCTET_LENGTH", 1, lambda value: len(value.encode("utf-8")))
        db.create_function("JSON_ARRAY", 0, lambda: "[]")
        db.create_function(
            "JSON_TYPE",
            1,
            lambda value: (
                "ARRAY"
                if isinstance(json.loads(value), list)
                else "OBJECT"
                if isinstance(json.loads(value), dict)
                else "SCALAR"
            ),
        )
        db.create_function("JSON_LENGTH", 1, lambda value: len(json.loads(value)))
        db.create_function(
            "JSON_CONTAINS",
            3,
            lambda value, candidate, path: int(
                json.loads(candidate) in (json.loads(value).get(path.removeprefix("$.")) or [])
            ),
        )
        # SQLite JSON_EXTRACT 已将字符串标量解码；只适配该原生返回值。
        db.create_function("JSON_UNQUOTE", 1, lambda value: value)

    event.listen(engine, "connect", sqlite_functions)
    metadata = MetaData()
    for original in Base.metadata.sorted_tables:
        table = original.to_metadata(metadata)
        for column in table.columns:
            kind = column.type.python_type
            column.type = {
                int: Integer,
                float: Float,
                str: String,
                datetime: DateTime,
                dict: JSON,
                bytes: LargeBinary,
            }[kind]()
            if column.server_default is not None and column.computed is None:
                if "CURRENT_TIMESTAMP" in str(column.server_default.arg):
                    column.server_default.arg = text("CURRENT_TIMESTAMP")
    metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    from short_drama.domain.identity.accounts.user import User
    from short_drama.service.base import utcnow

    session.add(
        User(
            id=1,
            username="legacy_fixture",
            display_name="Legacy",
            email="legacy@example.test",
            password_hash="test-only",
            status="active",
            email_verified_at=utcnow(),
            created_at=utcnow(),
        )
    )
    session.commit()
    session.info["actor"] = actor()
    return session


def config(session, kind="image", identifier=1):
    now = datetime(2026, 1, 1)
    row = AIModelConfig(
        id=identifier,
        service_type=kind,
        name="Test model",
        model_key="model",
        connection=AIProviderConnection(
            id=identifier,
            owner_user_id=1,
            preset_key="test",
            display_name="Test provider",
            base_url="https://ark.cn-beijing.volces.com/api/v3",
            api_key_cipher="encrypted-secret",
        ),
        enabled=1,
        is_deleted=0,
        is_default=1,
        row_version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.commit()
    return row


settings = SimpleNamespace(generation_archive_budget_seconds=86400)
