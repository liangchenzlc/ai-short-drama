"""隔离真实 MySQL 验证统一模型、旧目录回填和凭据/版本保护。"""

import base64
import importlib.util
import json
import re
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from short_drama.core.crypto import KeyCipher
from short_drama.core.exceptions import Conflict, WorkflowError
from short_drama.domain import AIModelConfig, CanvasChannelModel, CanvasModelCatalog
from short_drama.domain.identity.accounts.user import User
from short_drama.schemas.canvas.workspace.workspace import CanvasWorkspacePreferencesRequest
from short_drama.service.base import utcnow
from short_drama.service.canvas.models.model_catalog import CanvasModelCatalogService
from short_drama.service.canvas.workspace.workspace import CanvasWorkspaceService
from tests.integration.canvas.document.test_canvas_workspace import actor
from tests.integration.conftest import isolated_mysql_database
from tests.support.model_config import ModelConfigFixture as AIModelConfigService

pytestmark = pytest.mark.integration
CIPHER = KeyCipher(base64.b64encode(b"h" * 32).decode())
PROFILE = {
    "version": 1,
    "api_format": "openai",
    "protocol": "chat-completion",
    "capability_config": {
        "text": {"streaming": False, "references": {"maxImages": 2, "maxImageBytes": 1048576}}
    },
}


def migration_module():
    path = Path(__file__).resolve().parents[4] / "scripts" / "host_model_runtime_migration.py"
    spec = importlib.util.spec_from_file_location("host_model_runtime_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def legacy_session(tmp_path):
    repo = Path(__file__).resolve().parents[5]
    source = (repo / "docs/database/schema/schema.mysql8.sql").read_text(encoding="utf-8")
    prior = (repo / "backend/tests/fixtures/model_config/legacy_model_configs.sql").read_text(
        encoding="utf-8"
    )
    source = re.sub(
        r"CREATE TABLE `ai_model_configs` \(.*?;\n", lambda _match: prior, source, flags=re.S
    )
    source = re.sub(
        r"CREATE TABLE `ai_(provider_connections|model_config_receipts)` \(.*?;\n",
        "",
        source,
        flags=re.S,
    )
    schema = tmp_path / "schema.sql"
    schema.write_text(source, encoding="utf-8")
    with closing(isolated_mysql_database(schema_path=schema)) as databases:
        engine = next(databases)
        with Session(engine, expire_on_commit=False) as session:
            with session.begin():
                session.add(
                    User(
                        id=1,
                        username="legacy",
                        display_name="Legacy",
                        email="legacy@example.test",
                        password_hash="test-only",
                        status="active",
                        created_at=utcnow(),
                    )
                )
            yield session


def legacy_catalog(session, *, broken_second=False, corrupt_credentials=False):
    LegacyModel = migration_module().legacy_model_mapper(session.get_bind())
    now = utcnow()
    profiles = [
        {
            "model": "legacy-model",
            "capability": "text",
            "protocol": "chat-completion",
            "capabilityConfig": deepcopy(PROFILE["capability_config"]),
        }
    ]
    if broken_second:
        profiles.append(
            {
                **profiles[0],
                "model": "broken-model",
                "capabilityConfig": {"text": {"references": {"maxImages": "invalid"}}},
            }
        )
    with session.begin():
        for index, profile in enumerate(profiles):
            session.add(
                LegacyModel(
                    id=101 + index,
                    owner_user_id=1,
                    service_type="text",
                    name="旧配置",
                    provider="openai",
                    model_key=profile["model"],
                    base_url="https://model.example/v1",
                    apikey=CIPHER.encrypt("current-host-key"),
                    enabled=1,
                    is_deleted=0,
                    is_default=int(index == 0),
                    row_version=7,
                    created_at=now,
                    updated_at=now,
                    created_by=1,
                    updated_by=1,
                )
            )
        session.flush()
        for index, profile in enumerate(profiles):
            session.add(
                CanvasChannelModel(
                    id=201 + index,
                    user_id=1,
                    channel_key="old-channel",
                    model_key=profile["model"],
                    model_config_id=101 + index,
                    created_at=now,
                    updated_at=now,
                    created_by=1,
                    updated_by=1,
                )
            )
        session.add(
            CanvasModelCatalog(
                id=301,
                user_id=1,
                channels_json=[
                    {
                        "id": "old-channel",
                        "name": "旧渠道",
                        "apiFormat": "openai",
                        "baseUrl": "https://model.example/v1",
                        "models": [p["model"] for p in profiles],
                        "modelProfiles": profiles,
                        "enabled": True,
                    }
                ],
                credentials_cipher="broken"
                if corrupt_credentials
                else CIPHER.encrypt(
                    json.dumps(
                        {
                            "old-channel": {
                                "apiKey": "old-catalog-key",
                                "secretKey": "stored-second-key",
                                "headers": {"X-Provider-Key": "private-header"},
                            }
                        }
                    )
                ),
                created_at=now,
                updated_at=now,
                created_by=1,
                updated_by=1,
            )
        )


def test_runtime_ddl_additive_reentry_and_exact_type_check(legacy_session):
    migration = migration_module()
    engine = legacy_session.get_bind()
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE ai_model_configs DROP COLUMN runtime_profile")
        connection.exec_driver_sql(
            "ALTER TABLE ai_model_configs DROP COLUMN runtime_credentials_cipher"
        )
        connection.exec_driver_sql(
            "ALTER TABLE canvas_channel_models DROP COLUMN runtime_migrated_at"
        )
        assert migration.inspect_runtime_schema(connection)["missing"] == [
            "ai_model_configs.runtime_profile",
            "ai_model_configs.runtime_credentials_cipher",
            "canvas_channel_models.runtime_migrated_at",
        ]
    executed = []

    def collect(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.startswith(
            (
                "ALTER TABLE ai_model_configs ADD COLUMN",
                "ALTER TABLE canvas_channel_models ADD COLUMN",
            )
        ):
            executed.append(statement)

    event.listen(engine, "before_cursor_execute", collect)
    try:
        assert migration.apply_schema(engine)["status"] == "ready"
        assert migration.apply_schema(engine)["status"] == "ready"
    finally:
        event.remove(engine, "before_cursor_execute", collect)
    assert len(executed) == 3
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE ai_model_configs MODIFY runtime_profile TEXT NULL")
    with pytest.raises(RuntimeError, match="不兼容"):
        migration.apply_schema(engine)


def test_catalog_backfill_keeps_identity_current_key_default_alias_and_is_noop(legacy_session):
    legacy_catalog(legacy_session)
    engine = legacy_session.get_bind()
    migration = migration_module()
    report = migration.backfill_catalogs(engine, CIPHER)
    assert report["migrated"] == 1 and report["api_key_difference_ids"] == ["101"]
    with Session(engine) as session, session.begin():
        config = session.get(migration.legacy_model_mapper(engine), 101)
        assert config.row_version == 8 and config.is_default == 1
        assert config.owner_user_id == 1 and CIPHER.decrypt(config.apikey) == "current-host-key"
        assert config.runtime_profile == PROFILE
        assert "private-header" not in config.runtime_credentials_cipher
        encrypted = config.runtime_credentials_cipher
        extra = json.loads(CIPHER.decrypt(encrypted))
        assert extra == {
            "secretKey": "stored-second-key",
            "headers": {"X-Provider-Key": "private-header"},
        }
        assert session.scalar(select(CanvasChannelModel.model_config_id)) == 101
        catalog = session.get(CanvasModelCatalog, 301)
        assert "private-header" not in json.dumps(catalog.channels_json)
        config.runtime_profile = {**PROFILE, "default_options": {"temperature": 0.4}}
        config.row_version = 9
    assert migration.backfill_catalogs(engine, CIPHER)["migrated"] == 0
    with Session(engine) as session, session.begin():
        config = session.get(migration.legacy_model_mapper(engine), 101)
        assert config.row_version == 9 and config.runtime_credentials_cipher == encrypted
        assert config.runtime_profile["default_options"] == {"temperature": 0.4}
        assert session.scalar(select(CanvasChannelModel.runtime_migrated_at)) is not None
        config.runtime_profile = None
        config.row_version = 10
    assert migration.backfill_catalogs(engine, CIPHER)["migrated"] == 0
    with Session(engine) as session, session.begin():
        config = session.get(migration.legacy_model_mapper(engine), 101)
        assert config.runtime_profile is None and config.row_version == 10


@pytest.mark.parametrize("options", [{"broken_second": True}, {"corrupt_credentials": True}])
def test_backfill_invalid_catalog_rolls_back_every_row_without_logging_secrets(
    legacy_session, options, caplog
):
    legacy_catalog(legacy_session, **options)
    engine = legacy_session.get_bind()
    with pytest.raises(RuntimeError, match="回填已回滚"):
        migration_module().backfill_catalogs(engine, CIPHER)
    with Session(engine) as session, session.begin():
        rows = list(session.scalars(select(migration_module().legacy_model_mapper(engine))))
        assert rows and all(row.runtime_profile is None and row.row_version == 7 for row in rows)
    assert "current-host-key" not in caplog.text and "private-header" not in caplog.text


def test_backfill_binding_without_catalog_is_not_silently_skipped(legacy_session):
    legacy_catalog(legacy_session)
    with legacy_session.begin():
        legacy_session.delete(legacy_session.get(CanvasModelCatalog, 301))
    with pytest.raises(RuntimeError, match="本人目录缺失"):
        migration_module().backfill_catalogs(legacy_session.get_bind(), CIPHER)
    with legacy_session.begin():
        config = legacy_session.get(
            migration_module().legacy_model_mapper(legacy_session.get_bind()), 101
        )
        binding = legacy_session.get(CanvasChannelModel, 201)
        assert config.runtime_profile is None and config.row_version == 7
        assert binding.runtime_migrated_at is None


def create_host(service, **changes):
    return service.create(
        {
            "service_type": "text",
            "name": "宿主模型",
            "provider": "自定义服务",
            "model_key": "original-model",
            "base_url": "https://model.example/v1",
            "apikey": "first-key",
            "runtime_profile": deepcopy(PROFILE),
            "headers": [{"name": "X-Provider-Key", "value": "first-header"}],
            **changes,
        }
    )


def test_host_update_runtime_key_alias_and_preferences_cannot_overwrite_models(legacy_session):
    from scripts.provider_connections_migration import apply

    db_session = legacy_session
    legacy_catalog(db_session)
    migration_module().backfill_catalogs(db_session.get_bind(), CIPHER)
    apply(db_session.get_bind(), CIPHER, reviewed=True)
    db_session.info["actor"] = actor()
    service = AIModelConfigService(db_session, cipher=CIPHER)
    model = service.get(101)
    updated_profile = {
        **PROFILE,
        "capability_config": {"text": {"references": {"maxImages": 0}}},
    }
    changed = service.update(
        101,
        {
            "row_version": model.row_version,
            "model_key": "renamed-model",
            "apikey": "fresh-key",
            "headers": [{"name": "X-Provider-Key", "value": "fresh-header"}],
            "secret_key": None,
            "runtime_profile": updated_profile,
        },
    )
    assert changed.row_version == model.row_version + 1
    catalog = CanvasModelCatalogService(db_session, cipher=CIPHER)
    with db_session.begin():
        config = db_session.get(AIModelConfig, 101)
        assert catalog.refresh_runtime_model_locked(config)
        # 后续持锁读取会 populate_existing，先落库刷新后的能力与版本。
        db_session.flush()
        cache = deepcopy(config.capability_cache)
        assert cache["adapter"] == "openai_chat.v1"
        assert cache["canvas_text_capability"] == updated_profile["capability_config"]["text"]
        assert config.row_version == changed.row_version + 1
        credentials = catalog.runtime_credentials_locked(config.id, "openai_chat.v1")
        assert credentials == {
            "apiKey": "fresh-key",
            "secretKey": "",
            "headers": {"X-Provider-Key": "fresh-header"},
        }
        assert config.capability_cache == cache and config.runtime_profile == updated_profile
        assert config.row_version == changed.row_version + 1
    workspace = CanvasWorkspaceService(db_session, cipher=CIPHER)
    models = workspace.read_models()
    assert len(models["models"]) == 1 and models["channels"] == []
    assert models["models"][0]["id"] == "101"
    assert models["models"][0]["model_key"] == "renamed-model"
    saved = workspace.save_preferences(
        CanvasWorkspacePreferencesRequest(
            expected_row_version=models["row_version"],
            preferences={"textModel": "host-101::renamed-model"},
        )
    )
    assert saved["preferences"] == {"textModel": "host-101::renamed-model"}
    version = service.get(101).row_version
    assert version == changed.row_version + 1
    for channels in (
        [],
        [
            {
                "id": "old-channel",
                "name": "伪造旧更新",
                "baseUrl": "https://model.example/v1",
                "models": ["legacy-model"],
                "modelProfiles": [
                    {"model": "legacy-model", "capability": "text", "protocol": "chat-completion"}
                ],
            }
        ],
    ):
        with pytest.raises(WorkflowError):
            workspace.save_preferences(
                CanvasWorkspacePreferencesRequest(
                    expected_row_version=saved["row_version"], preferences={}, channels=channels
                )
            )
    final = service.get(101)
    assert final.row_version == version and final.model_key == "renamed-model"
    assert final.enabled == 1 and final.is_deleted == 0 and not final.has_secret_key
    assert final.runtime_profile.model_dump(mode="json", exclude_none=True) == updated_profile
    with db_session.begin():
        config = db_session.get(AIModelConfig, 101)
        assert config.capability_cache == cache
        assert catalog.runtime_credentials_locked(config.id, "openai_chat.v1") == credentials


def test_runtime_crud_redacts_preserves_and_clears_credentials_with_cas(db_session):
    db_session.info["actor"] = actor()
    service = AIModelConfigService(db_session, cipher=CIPHER)
    model = create_host(service, secret_key="private-second-key")
    public = json.dumps(model.model_dump(mode="json"))
    assert "private-second-key" not in public and "first-header" not in public
    assert model.has_secret_key and model.headers[0].has_value
    preserved = service.update(
        model.id,
        {"row_version": model.row_version, "headers": [{"name": "x-provider-key", "value": ""}]},
    )
    assert preserved.row_version == model.row_version
    changed = service.update(
        model.id,
        {"row_version": preserved.row_version, "secret_key": None, "headers": [], "apikey": None},
    )
    assert not changed.has_api_key and not changed.has_secret_key and changed.headers == []
    with pytest.raises(Conflict):
        service.update(model.id, {"row_version": model.row_version, "apikey": "stale-key"})
    assert service.get(model.id).row_version == changed.row_version


def test_provider_split_keeps_ids_default_and_host_binding_while_merging_only_same_account(
    legacy_session,
):
    from scripts.provider_connections_migration import apply, migration_plan
    from short_drama.domain import AIProviderConnection

    db = legacy_session
    engine = db.get_bind()
    legacy_catalog(db)
    migration_module().backfill_catalogs(engine, CIPHER)
    LegacyModel = migration_module().legacy_model_mapper(engine)
    now = utcnow()
    with db.begin():
        db.add(
            User(
                id=2,
                username="other",
                display_name="Other",
                email="other@example.test",
                password_hash="test-only",
                status="active",
                created_at=now,
            )
        )
        db.flush()
        for identifier, owner, key in (
            (102, 1, "current-host-key"),
            (103, 1, "another-key"),
            (104, 2, "current-host-key"),
            (105, 1, "current-host-key"),
        ):
            db.add(
                LegacyModel(
                    id=identifier,
                    owner_user_id=owner,
                    name=f"Fixture {identifier}",
                    service_type="image",
                    model_key="image",
                    provider="openai",
                    base_url="https://model.example/v1",
                    apikey=CIPHER.encrypt(key),
                    enabled=1,
                    is_deleted=0,
                    is_default=0,
                    row_version=8,
                    created_at=now,
                    updated_at=now,
                    created_by=owner,
                    updated_by=owner,
                )
            )
        db.flush()
        before = {
            row.id: (row.is_default, row.row_version) for row in db.scalars(select(LegacyModel))
        }
    with engine.connect() as connection:
        report, _ = migration_plan(connection, CIPHER)
    # Keep the old canvas name distinct from the OpenAI preset label.
    assert report["models"] == 5 and report["cipher_identity_changes"] == [105]
    report = apply(engine, CIPHER, reviewed=True)
    assert report["stage"] == "ready"
    assert apply(engine, CIPHER, reviewed=True) == {"stage": "ready"}
    with db.begin():
        rows = {row.id: row for row in db.scalars(select(AIModelConfig))}
        assert {
            identifier: (row.is_default, row.row_version) for identifier, row in rows.items()
        } == before
        assert rows[102].connection_id == rows[105].connection_id
        assert rows[102].connection_id != rows[103].connection_id
        assert rows[102].connection_id != rows[104].connection_id
        assert (
            CIPHER.decrypt(rows[102].apikey)
            == CIPHER.decrypt(rows[104].apikey)
            == "current-host-key"
        )
        assert db.scalar(select(CanvasChannelModel.model_config_id)) == 101
        assert len(list(db.scalars(select(AIProviderConnection)))) == report["connections"]
