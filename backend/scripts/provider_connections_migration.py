"""Offline split of model credentials. Run with writes stopped and a tested backup."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import bindparam, inspect, text
from sqlalchemy.dialects.mysql import dialect
from sqlalchemy.schema import CreateTable

from short_drama.ai.adapters.model_protocols import PRESETS_BY_ID, provider_model_url
from short_drama.core.config import Settings
from short_drama.core.crypto import KeyCipher
from short_drama.db.session import build_engine
from short_drama.domain import AIConfigReceipt, AIProviderConnection
from short_drama.domain.ai_config.management.models import TEST_CONNECTION_PRESET
from short_drama.service.ai_config.discovery.catalog import ModelDiscoveryError, normalize_base_url
from short_drama.service.ai_config.management.connections import credential_fields, provider_name
from short_drama.service.ai_config.management.runtime import decrypt_runtime_credentials

PATH = (
    Path(__file__).resolve().parents[2] / "docs/database/migrations/2026-11-29-provider-connections"
)
ADDED = "ALTER TABLE ai_model_configs ADD COLUMN connection_id BIGINT UNSIGNED NULL"
FINAL = """ALTER TABLE ai_model_configs
  MODIFY connection_id BIGINT UNSIGNED NOT NULL,
  ADD KEY idx_ai_model_connection (owner_user_id, connection_id),
  ADD KEY idx_ai_model_owner_type (owner_user_id, service_type, is_deleted, id),
  ADD CONSTRAINT fk_ai_model_connection FOREIGN KEY (owner_user_id, connection_id)
    REFERENCES ai_provider_connections (owner_user_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  DROP CHECK ck_ai_required_text,
  ADD CONSTRAINT ck_ai_required_text CHECK (
    CHAR_LENGTH(TRIM(name)) > 0 AND CHAR_LENGTH(TRIM(model_key)) > 0
  ),
  DROP INDEX uk_ai_model_create, DROP COLUMN create_key, DROP COLUMN create_hash,
  DROP COLUMN provider, DROP COLUMN base_url,
  DROP COLUMN apikey, DROP COLUMN runtime_credentials_cipher"""


def state(connection):
    columns = {item["name"]: item for item in inspect(connection).get_columns("ai_model_configs")}
    if "provider" not in columns:
        if "connection_id" in columns and not columns["connection_id"]["nullable"]:
            return "ready"
        raise RuntimeError("模型表处于未知结构，请从备份恢复后再继续")
    if "runtime_credentials_cipher" not in columns:
        raise RuntimeError("先完成旧版统一模型运行时迁移")
    return "backfill" if "connection_id" in columns else "legacy"


def catalog_inventory(connection, rows, cipher, report):
    by_id = {row["id"]: row for row in rows}
    bindings = connection.execute(
        text(
            "SELECT id,user_id,channel_key,model_key,model_config_id,runtime_migrated_at "
            "FROM canvas_channel_models"
        )
    ).mappings()
    bound = {}
    for binding in bindings:
        model = by_id.get(binding["model_config_id"])
        if model is None or model["owner_user_id"] != binding["user_id"]:
            raise RuntimeError(f"画布绑定 {binding['id']} 与模型归属不一致")
        if (
            binding["runtime_migrated_at"] is None
            and not model["runtime_profile"]
            and not model["is_deleted"]
        ):
            raise RuntimeError(f"画布绑定 {binding['id']} 需要先完成旧目录回填")
        bound[binding["user_id"], binding["channel_key"], binding["model_key"]] = model["id"]
    labels = {}
    for user, channels, encrypted in connection.execute(
        text("SELECT user_id,channels_json,credentials_cipher FROM canvas_model_catalogs")
    ):
        channels = json.loads(channels) if isinstance(channels, str) else channels
        secrets = json.loads(cipher.decrypt(encrypted)) if encrypted else {}
        for channel in channels:
            channel_id = channel["id"]
            for key in channel.get("models", []):
                model_id = bound.get((user, channel_id, key))
                if model_id is None:
                    report["unbound_catalog_models"] += 1
                    continue
                labels[model_id] = channel.get("name") or channel_id
                model = by_id[model_id]
                previous = secrets.get(channel_id, {})
                if previous.get("apiKey") and previous["apiKey"] != (
                    cipher.decrypt(model["apikey"]) if model["apikey"] else ""
                ):
                    report["catalog_key_mismatch_ids"].append(model_id)
    return labels


def migration_plan(connection, cipher):
    rows = list(connection.execute(text("SELECT * FROM ai_model_configs ORDER BY id")).mappings())
    report = {
        "models": len(rows),
        "unbound_catalog_models": 0,
        "catalog_key_mismatch_ids": [],
        "custom_name_candidates": {},
        "cipher_identity_changes": [],
        "address_identity_changes": [],
        "incompatible_address_ids": [],
    }
    labels = catalog_inventory(connection, rows, cipher, report)
    test_models = set(
        connection.scalars(
            text("""
        SELECT DISTINCT config_id FROM ai_generation_records
        WHERE config_snapshot->>'$.canvas_model_test' = 'true'
    """)
        )
    )
    groups = {}
    for row in rows:
        try:
            group, values = _connection_values(
                row,
                labels.get(row["id"]),
                cipher,
                report,
                test_only=bool(row["is_deleted"] and row["id"] in test_models),
            )
        except (ValueError, TypeError):
            raise RuntimeError(f"模型 {row['id']} 的凭据或地址无法解析，未重写") from None
        saved, ids = groups.setdefault(group, (values, []))
        ids.append(row["id"])
        if any(saved[key] != values[key] for key in ("api_key_cipher", "extra_credentials_cipher")):
            report["cipher_identity_changes"].append(row["id"])
    changed = sorted(set(report["cipher_identity_changes"] + report["address_identity_changes"]))
    report["connections"] = len(groups)
    report["active_runs_to_settle"] = []
    report["memory_jobs_to_settle"] = []
    report["generation_records_to_review"] = []
    if changed:
        statement = text(
            "SELECT id FROM agent_runs "
            "WHERE active_conversation_id IS NOT NULL AND model_config_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        report["active_runs_to_settle"] = list(connection.scalars(statement, {"ids": changed}))
        report["memory_jobs_to_settle"] = affected_ids(
            connection,
            """
            SELECT jobs.id FROM agent_memory_jobs AS jobs
            JOIN agent_runs AS runs ON jobs.run_id=runs.id
            WHERE jobs.status IN ('pending','running') AND runs.model_config_id IN :ids
        """,
            changed,
        )
        report["generation_records_to_review"] = affected_ids(
            connection,
            """
            SELECT id FROM ai_generation_records
            WHERE status IN ('prepared','sent','unknown') AND config_id IN :ids
              AND credential_cipher IS NULL
              AND config_snapshot->>'$.credential_identity' IS NOT NULL
        """,
            changed,
        )
    return report, list(groups.values())


def affected_ids(connection, query, ids):
    statement = text(query).bindparams(bindparam("ids", expanding=True))
    return list(connection.scalars(statement, {"ids": ids}))


def _connection_values(row, label, cipher, report, *, test_only=False):
    preset = TEST_CONNECTION_PRESET if test_only else row["provider"]
    base = row["base_url"]
    if base and not test_only:
        try:
            base = normalize_base_url(base)
        except ModelDiscoveryError:
            base = row["base_url"]
    registered = PRESETS_BY_ID.get(preset)
    if (
        registered
        and provider_model_url(preset, registered["base_url"], row["service_type"]) == base
    ):
        base = registered["base_url"]
    effective = provider_model_url(preset, base, row["service_type"])
    if effective != row["base_url"]:
        if normalize_base_url(effective) != normalize_base_url(row["base_url"]):
            report["incompatible_address_ids"].append(row["id"])
        else:
            report["address_identity_changes"].append(row["id"])
    name = (label or provider_name(preset, base))[:120]
    if preset == "custom" and not label:
        report["custom_name_candidates"][row["id"]] = name
    plain = cipher.decrypt(row["apikey"]) if row["apikey"] else ""
    extension = decrypt_runtime_credentials(
        SimpleNamespace(runtime_credentials_cipher=row["runtime_credentials_cipher"]), cipher
    )
    group = (
        row["owner_user_id"],
        preset,
        name,
        base,
        plain,
        extension["secretKey"],
        row["id"] if test_only else None,  # Test admission verifies the exact frozen identity.
        tuple(sorted((key.lower(), value) for key, value in extension["headers"].items())),
    )
    return group, {
        "id": row["id"],
        "owner_user_id": row["owner_user_id"],
        "preset_key": preset,
        "display_name": name,
        "base_url": base,
        "api_key_cipher": row["apikey"],
        "extra_credentials_cipher": row["runtime_credentials_cipher"],
        "credential_fields": credential_fields(extension),
    }


def apply(engine, cipher, *, reviewed=False):
    with engine.connect() as connection:
        stage = state(connection)
        if stage == "ready":
            return {"stage": stage}
        report, groups = migration_plan(connection, cipher)
    blockers = (
        "active_runs_to_settle",
        "memory_jobs_to_settle",
        "generation_records_to_review",
        "incompatible_address_ids",
    )
    if any(report[key] for key in blockers):
        raise RuntimeError("切换前须处理仍引用旧模型身份的任务或地址；请查看 --precheck 结果")
    if not reviewed and any(
        report[key]
        for key in (
            "unbound_catalog_models",
            "catalog_key_mismatch_ids",
            "custom_name_candidates",
            "cipher_identity_changes",
            "address_identity_changes",
        )
    ):
        raise RuntimeError("请先运行 --precheck 确认目录差异、名称及旧凭据身份，再加 --reviewed")
    for model in (AIProviderConnection, AIConfigReceipt):
        model.__table__.create(engine, checkfirst=True)
    if stage == "legacy":
        with engine.begin() as connection:
            connection.exec_driver_sql(ADDED)
    with engine.begin() as connection:
        current = set(connection.scalars(text("SELECT id FROM ai_provider_connections")))
        update = text(
            "UPDATE ai_model_configs SET connection_id=:target "
            "WHERE owner_user_id=:owner AND id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        for values, ids in groups:
            if values["id"] not in current:
                connection.execute(AIProviderConnection.__table__.insert(), values)
            connection.execute(
                update, {"target": values["id"], "owner": values["owner_user_id"], "ids": ids}
            )
        if connection.scalar(
            text("SELECT COUNT(*) FROM ai_model_configs WHERE connection_id IS NULL")
        ):
            raise RuntimeError("回填不完整；保留旧列，不切换结构")
    with engine.begin() as connection:
        connection.exec_driver_sql(FINAL)
    return {"stage": "ready", **report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--precheck", action="store_true")
    command.add_argument("--apply", action="store_true")
    command.add_argument("--export", action="store_true")
    parser.add_argument(
        "--reviewed",
        action="store_true",
        help="Accept the catalog and credential report; use only after reviewing precheck",
    )
    args = parser.parse_args()
    if args.export:
        PATH.mkdir(parents=True, exist_ok=True)
        ddl = (
            str(CreateTable(model.__table__).compile(dialect=dialect())).strip()
            for model in (AIProviderConnection, AIConfigReceipt)
        )
        (PATH / "001-expand.sql").write_text(
            (";\n\n".join([*ddl, ADDED]) + ";\n").replace(", \n", ",\n"),
            encoding="utf-8",
            newline="\n",
        )
        (PATH / "002-finalize.sql").write_text(FINAL + ";\n", encoding="utf-8", newline="\n")
        return 0
    settings = Settings()
    engine = build_engine(settings)
    cipher = KeyCipher(
        settings.encryption_key.get_secret_value() if settings.encryption_key else None
    )
    try:
        if args.apply:
            result = apply(engine, cipher, reviewed=args.reviewed)
        else:
            with engine.connect() as connection:
                stage = state(connection)
                result = {"stage": stage}
                if stage != "ready":
                    result.update(migration_plan(connection, cipher)[0])
        print(json.dumps(result, ensure_ascii=False))
    except (RuntimeError, ValueError) as error:
        print(str(error))
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
