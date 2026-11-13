"""Read-only workbench preview against the frozen, real MySQL legacy schema."""

import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import MetaData, inspect, text

from scripts.workbench_migration import inspect_legacy
from tests.integration.conftest import isolated_mysql_database

SCHEMA = Path(__file__).resolve().parents[3] / "fixtures/workbench_legacy/schema.mysql8.sql"
STANDARD_PROJECT_ID = 100
CANVAS_PROJECT_ID = 200
# Hand-checked fixture keys, independent of the preview's ownership traversal.
DELETED_KEYS = {
    "project_story_settings": [{"project_id": 100}],
    "project_scripts": [{"id": 110}],
    "project_script_revisions": [{"id": 111}],
    "assets": [{"id": 120}],
    "asset_versions": [{"id": 121}],
    "asset_version_media_references": [{"id": 122}],
    "asset_image_candidates": [{"id": 123}],
    "shot_scripts": [{"id": 130}],
    "shot_assets": [{"id": 131}],
    "script_shot_records": [{"id": 132}],
    "shot_images": [{"id": 133}],
    "shot_videos": [{"id": 134}],
    "media_recycle_bin": [{"id": 135}],
    "image_groups": [{"id": 140}],
    "image_group_items": [{"id": 141}],
    "image_operations": [{"id": 142}],
    "user_creation_drafts": [{"id": 150}, {"id": 151}],
    "project_assemblies": [{"id": 160}],
    "project_assembly_clips": [{"id": 161}],
    "project_render_jobs": [{"id": 162}],
    "project_sounds": [{"assembly_id": 160}],
    "sound_media_references": [{"assembly_id": 160, "media_id": 401}],
    "project_sound_modes": [{"project_id": 100}],
    "project_voice_defaults": [{"project_id": 100}],
    "character_voices": [{"project_id": 100, "asset_id": 120}],
    "shot_dialogues": [{"shot_id": 130}],
    "agent_artifacts": [{"id": 2007}],
}


def normalized(value):
    if isinstance(value, bytes):
        return {"sha256": hashlib.sha256(value).hexdigest(), "length": len(value)}
    if isinstance(value, (datetime, Decimal)):
        return str(value)
    raise TypeError(type(value).__name__)


def preserved_fingerprint(connection):
    """Hash ordered keys and all field values, including opaque execution bytes."""
    inspector = inspect(connection)
    content = {}
    for name in sorted(inspector.get_table_names()):
        keys = inspector.get_pk_constraint(name)["constrained_columns"]
        order = ",".join(f"`{key}`" for key in keys)
        rows = connection.execute(text(f"SELECT * FROM `{name}` ORDER BY {order}")).mappings()
        content[name] = [
            dict(row)
            for row in rows
            if not any(
                all(row[key] == value for key, value in entry.items())
                for entry in DELETED_KEYS.get(name, [])
            )
        ]
    source = json.dumps(content, sort_keys=True, default=normalized, ensure_ascii=False)
    return hashlib.sha256(source.encode()).hexdigest()


def seed_legacy(connection):
    metadata = MetaData()
    metadata.reflect(connection)
    now = datetime(2026, 11, 11)

    def put(table_name, **values):
        connection.execute(metadata.tables[table_name].insert().values(**values))

    put(
        "users",
        id=1,
        username="migration",
        display_name="Migration",
        password_hash="fixture",
        status="active",
        email="migration@example.test",
        email_verified_at=now,
        created_at=now,
    )
    for identifier, mode in [(100, "standard"), (200, "infinite_canvas")]:
        put("projects", id=identifier, owner_user_id=1, name=mode, workspace_mode=mode)
    put(
        "ai_model_configs",
        id=300,
        owner_user_id=1,
        service_type="image",
        name="fixture",
        model_key="fixture",
        provider="fixture",
        apikey="must-not-reach-stdout",
    )
    for identifier, project, user in [(401, 100, None), (402, None, 1), (403, 200, None)]:
        put(
            "media_files",
            id=identifier,
            project_id=project,
            scope_user_id=user,
            format_code="image/png",
            storage_locator=f"minio://image/fixture-{identifier}",
        )
    put("project_scripts", id=110, project_id=100, position=1, content="old script")
    put(
        "project_script_revisions",
        id=111,
        project_id=100,
        script_id=110,
        before_content="old revision",
        after_content="old script",
        before_version=1,
        after_version=2,
        source="manual",
        created_at=now,
    )
    put(
        "project_story_settings",
        project_id=100,
        synopsis="old",
        character_bios="old",
        created_at=now,
        updated_at=now,
    )
    put("assets", id=120, project_id=100, position=1, kind="character", name="old asset")
    put(
        "asset_versions",
        id=121,
        asset_id=120,
        version=1,
        source_row_version=1,
        snapshot_json={"name": "old asset"},
        content_hash="a" * 64,
    )
    connection.execute(metadata.tables["assets"].update().values(current_version_id=121))
    put(
        "asset_version_media_references",
        id=122,
        asset_id=120,
        version_id=121,
        purpose="representation",
        role="primary",
        ordinal=0,
        media_id=401,
    )
    put("asset_image_candidates", id=123, asset_id=120, media_id=401)
    put("shot_scripts", id=130, project_id=100, position=1, script="old shot")
    put("shot_assets", id=131, project_id=100, shot_id=130, asset_id=120)
    put("script_shot_records", id=132, script_id=110, shot_id=130, batch_id=800, model_id=300)
    put("shot_images", id=133, project_id=100, shot_id=130, media_id=401)
    put("shot_videos", id=134, project_id=100, shot_id=130, duration=1000, media_id=401)
    put(
        "media_recycle_bin",
        id=135,
        shot_id=130,
        media_id=401,
        layout="single",
        resolution="2K",
        reason="replaced",
    )
    put(
        "image_groups",
        id=140,
        asset_id=120,
        project_id=100,
        kind="generation",
        status="ready",
        expected_count=1,
        primary_mode="auto",
        primary_version=1,
        source_context={"asset_id": "120"},
        created_at=now,
    )
    put(
        "image_group_items",
        id=141,
        group_id=140,
        output_index=1,
        media_id=401,
        item_version=1,
        origin={"type": "generation"},
        created_at=now,
    )
    put(
        "image_operations",
        id=142,
        item_id=141,
        project_id=100,
        source_media_id=401,
        source_version=1,
        operation_type="crop",
        parameters={},
        prepared_data={},
        request_key="fixture",
        request_hash="b" * 64,
        status="succeeded",
        created_by=1,
        created_at=now,
    )
    put(
        "user_creation_drafts",
        id=150,
        user_id=1,
        project_id=100,
        object_id=120,
        purpose="asset_image",
    )
    put(
        "user_creation_drafts",
        id=151,
        user_id=1,
        project_id=100,
        object_id=100,
        purpose="novel_adaptation",
    )
    put("project_assemblies", id=160, project_id=100, aspect="16:9", created_at=now, updated_at=now)
    put(
        "project_assembly_clips",
        id=161,
        assembly_id=160,
        shot_id=130,
        position=1,
        source_type="shot",
        trim_in_ms=0,
        trim_out_ms=1000,
        media_id=401,
    )
    put(
        "project_render_jobs",
        id=162,
        assembly_id=160,
        kind="export",
        snapshot={},
        context_hash="c" * 64,
        idempotency_key="fixture-render",
        request_hash="d" * 64,
        next_run_at=now,
        created_at=now,
        updated_at=now,
    )
    put("project_sounds", assembly_id=160, row_version=1, document={}, updated_at=now)
    put("sound_media_references", assembly_id=160, media_id=401)
    put("project_sound_modes", project_id=100, row_version=1, mode="legacy")
    put("project_voice_defaults", project_id=100, row_version=1, voices={})
    put("character_voices", project_id=100, asset_id=120, row_version=1)
    put("shot_dialogues", shot_id=130, row_version=1, document={})
    for identifier, project, user in [(501, 100, None), (502, None, 1), (503, 200, None)]:
        put(
            "async_tasks",
            id=identifier,
            project_id=project,
            scope_user_id=user,
            service_type="image",
            idempotency_key=f"fixture-task-{identifier}",
            request_hash="e" * 64,
            status="succeeded",
            finished_at=now,
            created_at=now,
            updated_at=now,
        )
        put(
            "ai_generation_records",
            id=identifier + 100,
            task_id=identifier,
            call_no=1,
            config_id=300,
            config_snapshot={},
            status="succeeded",
            request_data={"source": {"scene": "asset_image", "asset_id": "120"}}
            if identifier == 501
            else {"input": {"prompt": "personal or canvas"}},
        )
        put(
            "media_assets",
            id=identifier + 200,
            record_id=identifier + 100,
            output_index=1,
            media_id=identifier - 100,
            media_type="image",
            name=f"retained-{identifier}",
        )
    put(
        "generation_batches",
        id=800,
        project_id=100,
        scene="asset_image",
        config_id=300,
        config_version=1,
        scope={"asset_ids": ["120"]},
        status="succeeded",
        idempotency_key="fixture-batch",
        request_hash="f" * 64,
        created_at=now,
        updated_at=now,
    )
    put(
        "generation_batch_items",
        id=801,
        batch_id=800,
        source_id=120,
        name="frozen asset",
        task_id=501,
        status="succeeded",
    )
    put(
        "resource_imports",
        id=810,
        project_id=100,
        initiated_by=1,
        idempotency_key="1" * 64,
        source_type="media",
        source_id=402,
        result_id=401,
        snapshot={"media_id": "402"},
        status="succeeded",
        attempts=1,
        created_at=now,
    )
    put(
        "project_canvases",
        id=900,
        project_id=200,
        source_key="fixture-canvas",
        title="canvas",
        position=1,
        schema_version=1,
        row_version=1,
        properties_json={"media_id": "403"},
        created_at=now,
        updated_at=now,
        created_by=1,
        updated_by=1,
    )
    put(
        "canvas_style_profiles",
        id=901,
        scope_user_id=1,
        profile_json={"media_id": "402"},
        favorite=1,
        row_version=1,
        created_at=now,
        updated_at=now,
        created_by=1,
        updated_by=1,
    )
    put(
        "canvas_style_media_references",
        id=902,
        style_id=901,
        media_id=402,
        created_at=now,
        updated_at=now,
        created_by=1,
        updated_by=1,
    )
    put("agent_conversations", id=2000, owner_user_id=1, project_id=100, scope_version=3)
    put("agent_messages", id=2001, conversation_id=2000, seq=1, role="user", content="old task")
    put("agent_tasks", id=2002, conversation_id=2000, goal="old task", status="succeeded")
    put(
        "agent_runs",
        id=2003,
        conversation_id=2000,
        task_id=2002,
        trigger_message_id=2001,
        initiated_by=1,
        model_config_id=300,
        status="succeeded",
        finished_at=now,
        created_at=now,
        updated_at=now,
    )
    put("agent_execution_scopes", id=2004, owner_user_id=1, run_id=2003, scope_key="root")
    put(
        "agent_turns",
        id=2005,
        run_id=2003,
        scope_id=2004,
        turn_no=1,
        request_messages=[],
        response={"artifact_ids": ["2007"]},
    )
    put(
        "agent_tool_calls",
        id=2006,
        run_id=2003,
        scope_id=2004,
        turn_id=2005,
        call_index=1,
        provider_call_id="fixture",
        tool_name="old_tool",
        arguments={},
        arguments_hash="2" * 64,
        idempotency_key="3" * 64,
        result={"artifact_id": "2007"},
    )
    put(
        "agent_artifacts",
        id=2007,
        project_id=100,
        tool_call_id=2006,
        result_index=1,
        kind="script_candidate",
        script_id=110,
        created_by=1,
        source_snapshot={"project_id": "100", "script_id": "110"},
        metadata_json={},
    )
    put(
        "agent_graph_checkpoints",
        id=2010,
        owner_user_id=1,
        task_id=2002,
        run_id=2003,
        namespace="fixture",
        namespace_hash=b"\x00" * 32,
        checkpoint_id="fixture",
        graph_version="fixture",
        codec="fixture",
        payload=b"\x00\xff\x80opaque\x00",
    )


@pytest.fixture(scope="module")
def legacy_engine():
    with closing(isolated_mysql_database(schema_path=SCHEMA)) as databases:
        engine = next(databases)
        with engine.begin() as connection:
            seed_legacy(connection)
        yield engine


def test_preview_only_lists_authorized_creation_rows_and_preserves_history(legacy_engine):
    with legacy_engine.connect() as connection:
        before = preserved_fingerprint(connection)
        preview = inspect_legacy(connection)
        assert preview["project_ids"] == [STANDARD_PROJECT_ID]
        assert CANVAS_PROJECT_ID not in preview["project_ids"]
        assert {
            name: entry["primary_keys"]
            for name, entry in preview["delete_rows"].items()
            if entry["count"]
        } == DELETED_KEYS
        assert preview["historical_sources"]["generation_batch_items"]
        assert preview["historical_sources"]["ai_generation_records"]
        assert preview["historical_sources"]["agent_tool_calls"]
        assert preview["preserved"]["media_assets"]["count"] == 3
        assert preview["preserved"]["media_files"]["count"] == 3
        assert preview["preserved"]["agent_graph_checkpoints"]["primary_keys"] == [{"id": 2010}]
        assert len(preview["preserved"]["agent_graph_checkpoints"]["sha256"]) == 64
        assert not preview["blockers"]
        assert preserved_fingerprint(connection) == before


def test_unknown_foreign_dependency_blocks_apply_without_expanding_delete_rows(
    legacy_engine, tmp_path
):
    with legacy_engine.connect() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE unknown_asset_dependencies (id BIGINT PRIMARY KEY, "
            "asset_id BIGINT UNSIGNED NOT NULL, "
            "FOREIGN KEY (asset_id) REFERENCES assets(id))"
        )
        try:
            connection.exec_driver_sql("INSERT INTO unknown_asset_dependencies VALUES (1,120)")
            connection.commit()
            before = preserved_fingerprint(connection)
            preview = inspect_legacy(connection)
            assert any(b["table"] == "unknown_asset_dependencies" for b in preview["blockers"])
            assert "unknown_asset_dependencies" not in preview["delete_rows"]
            assert preview["preserved"]["unknown_asset_dependencies"]["primary_keys"] == [{"id": 1}]
            manifest, backup = tmp_path / "manifest.json", tmp_path / "backup.sql"
            manifest.write_text(json.dumps(preview), encoding="utf-8")
            backup.write_text("-- isolated fixture only", encoding="utf-8")
            result = cli(
                legacy_engine,
                "--apply",
                "--expected-database",
                preview["database"],
                "--manifest",
                manifest,
                "--backup-file",
                backup,
            )
            assert result.returncode != 0
            assert "migration_blocked" in result.stdout
            assert preserved_fingerprint(connection) == before
        finally:
            connection.exec_driver_sql("DROP TABLE unknown_asset_dependencies")
            connection.commit()


def test_unreviewed_json_reference_blocks_without_deleting_canvas_data(upgrade_engine, tmp_path):
    with upgrade_engine.connect() as connection:
        connection.exec_driver_sql(
            "UPDATE project_canvases SET properties_json="
            "JSON_OBJECT('unreviewed_asset_id','120') WHERE id=900"
        )
        preview = inspect_legacy(connection)
        assert any(
            b["table"] == "project_canvases" and b["code"] == "unreviewed_reference"
            for b in preview["blockers"]
        )
        assert "project_canvases" not in preview["delete_rows"]
        connection.commit()
        before = preserved_fingerprint(connection)
        manifest, backup = tmp_path / "unknown-json.json", tmp_path / "backup.sql"
        manifest.write_text(json.dumps(preview), encoding="utf-8")
        backup.write_text("-- isolated refusal fixture", encoding="utf-8")
        result = cli(
            upgrade_engine,
            "--apply",
            "--expected-database",
            preview["database"],
            "--manifest",
            manifest,
            "--backup-file",
            backup,
        )
        assert result.returncode != 0 and "migration_blocked" in result.stdout
        assert preserved_fingerprint(connection) == before


def test_mismatched_image_group_owner_is_preserved_and_blocks_its_dependencies(legacy_engine):
    with legacy_engine.connect() as connection:
        connection.exec_driver_sql("UPDATE image_groups SET project_id=200 WHERE id=140")
        preview = inspect_legacy(connection)
        assert preview["delete_rows"]["image_groups"]["count"] == 0
        assert preview["preserved"]["image_groups"]["primary_keys"] == [{"id": 140}]
        assert any(
            b["code"] == "owner_mismatch" and b["table"] == "image_groups"
            for b in preview["blockers"]
        )
        assert connection.scalar(text("SELECT project_id FROM image_groups WHERE id=140")) == 200


def test_preserved_fingerprint_changes_when_opaque_binary_history_changes(legacy_engine):
    with legacy_engine.connect() as connection:
        before = inspect_legacy(connection)["preserved"]["agent_graph_checkpoints"]
        connection.execute(
            text("UPDATE agent_graph_checkpoints SET payload=:payload WHERE id=2010"),
            {"payload": b"\x00\xffchanged\x00"},
        )
        after = inspect_legacy(connection)["preserved"]["agent_graph_checkpoints"]
        assert before["primary_keys"] == after["primary_keys"]
        assert before["sha256"] != after["sha256"]


def test_reviewed_historical_dialogue_snapshots_and_result_cursors_are_retained(legacy_engine):
    with legacy_engine.connect() as connection:
        connection.execute(
            text(
                "INSERT INTO agent_operations (id,task_id,run_id,scope_id,tool_call_id,tool_name,"
                "plan_revision,input_revision,payload_hash,arguments,result,result_refs,changes) "
                "VALUES (2011,2002,2003,2004,2006,'workbench__apply_standard_patch',1,0,:hash,"
                ":arguments,:result,:refs,:changes)"
            ),
            {
                "hash": "4" * 64,
                "arguments": json.dumps(
                    {"patch": {"actions": [{"document": {"lines": [{"character_id": "120"}]}}]}}
                ),
                "result": json.dumps(
                    {
                        "allowed_assets": [{"id": "120"}],
                        "allowed_shots": [{"id": "130"}],
                        "next": {"operation_id": "2011", "ids": ["120"]},
                    }
                ),
                "refs": json.dumps([{"kind": "asset", "id": "120"}]),
                "changes": json.dumps(
                    [{"kind": "asset", "id": "120", "after": {"current_version_id": "121"}}]
                ),
            },
        )
        connection.execute(
            text("UPDATE agent_tool_calls SET arguments=:arguments WHERE id=2006"),
            {"arguments": json.dumps({"parsed": {"operation_id": "2011", "ids": ["120"]}})},
        )
        connection.exec_driver_sql(
            "INSERT INTO audit_events (id,actor_user_id,project_id,object_type,object_id,action,"
            "request_id,source,created_at) VALUES "
            "(2012,1,100,'assets','120','update','fixture','browser',NOW(6))"
        )
        before = preserved_fingerprint(connection)
        preview = inspect_legacy(connection)
        assert not preview["blockers"]
        assert preview["historical_sources"]["audit_events"][0]["target_table"] == "assets"
        sources = preview["historical_sources"]["agent_operations"]
        assert {entry["target_table"] for entry in sources} == {
            "assets",
            "shot_scripts",
            "asset_versions",
        }
        assert any(
            entry["column"] == "arguments$.parsed.ids[0]"
            for entry in preview["historical_sources"]["agent_tool_calls"]
        )
        assert preserved_fingerprint(connection) == before


def cli(legacy_engine, *arguments):
    url = legacy_engine.url
    env = os.environ.copy()
    env.update(
        DB_HOST=url.host,
        DB_PORT=str(url.port or 3306),
        DB_USER=url.username,
        DB_PASSWORD=url.password,
        DB_NAME=url.database,
        PYTHONIOENCODING="utf-8",
    )
    return subprocess.run(
        [sys.executable, "scripts/workbench_migration.py", *map(str, arguments)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_cli_defaults_to_preview_and_keeps_stdout_to_a_safe_summary(legacy_engine, tmp_path):
    path = tmp_path / "preview.json"
    result = cli(legacy_engine, "--output", path)
    assert result.returncode == 0, result.stdout
    preview = json.loads(path.read_text(encoding="utf-8"))
    assert set(preview) == {
        "database",
        "schema_digest",
        "project_ids",
        "delete_rows",
        "preserved",
        "historical_sources",
        "blockers",
        "target_schema_digest",
        "migration_digest",
        "preserved_fingerprints",
    }
    assert preview["project_ids"] == [100]
    assert "must-not-reach-stdout" not in result.stdout + result.stderr + path.read_text()
    assert "primary_keys" not in result.stdout


def test_apply_rejects_missing_preconditions_without_connecting(tmp_path):
    result = subprocess.run(
        [sys.executable, "scripts/workbench_migration.py", "--apply"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "execution_requires" in result.stdout


@pytest.mark.parametrize(
    ("tamper", "code"),
    [
        ("database", "database_mismatch"),
        ("manifest", "manifest_mismatch"),
        ("backup", "backup_missing_or_empty"),
    ],
)
def test_apply_rejects_wrong_database_stale_manifest_or_missing_backup(
    legacy_engine, tmp_path, tamper, code
):
    with legacy_engine.connect() as connection:
        preview = inspect_legacy(connection)
    database = preview["database"]
    manifest, backup = tmp_path / "manifest.json", tmp_path / "backup.sql"
    if tamper == "database":
        database = "wrong_database"
    elif tamper == "manifest":
        preview["project_ids"] = []
    manifest.write_text(json.dumps(preview), encoding="utf-8")
    if tamper != "backup":
        backup.write_text("-- isolated fixture only", encoding="utf-8")
    result = cli(
        legacy_engine,
        "--apply",
        "--expected-database",
        database,
        "--manifest",
        manifest,
        "--backup-file",
        backup,
    )
    assert result.returncode != 0
    assert code in result.stdout


def test_verify_needs_manifest_and_database_but_no_backup(legacy_engine, tmp_path):
    manifest = tmp_path / "verify-preview.json"
    previewed = cli(legacy_engine, "--preview", "--output", manifest)
    assert previewed.returncode == 0, previewed.stdout
    with legacy_engine.connect() as connection:
        database = connection.scalar(text("SELECT DATABASE()"))
    verified = cli(
        legacy_engine, "--verify", "--expected-database", database, "--manifest", manifest
    )
    assert verified.returncode == 0, verified.stdout
    result = json.loads(verified.stdout)
    assert result["standard_project_ids"] == [100]
    assert result["preserved_fingerprints"]["media_files"]
    assert result["legacy_retryable_sources"] == 0


@pytest.fixture
def upgrade_engine():
    with closing(isolated_mysql_database(schema_path=SCHEMA)) as databases:
        engine = next(databases)
        with engine.begin() as connection:
            seed_legacy(connection)
        yield engine


def mysql_dump(engine, path):
    """Use the real deployment mysqldump; never connect a default application target."""
    import re

    assert re.fullmatch(r"short_drama_[a-f0-9]{32}_test", engine.url.database)
    container = subprocess.run(
        ["docker", "compose", "ps", "-q", "mysql"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert container
    env = os.environ.copy()
    env["MYSQL_PWD"] = engine.url.password
    result = subprocess.run(
        [
            "docker",
            "exec",
            "-e",
            "MYSQL_PWD",
            container,
            "mysqldump",
            "-u",
            engine.url.username,
            "--single-transaction",
            "--hex-blob",
            "--no-tablespaces",
            "--set-gtid-purged=OFF",
            "--skip-add-locks",
            engine.url.database,
        ],
        env=env,
        capture_output=True,
        check=True,
    )
    path.write_bytes(result.stdout)
    return container


def restore_dump(engine, path, container):
    import re

    assert re.fullmatch(r"short_drama_[a-f0-9]{32}_test", engine.url.database)
    env = os.environ.copy()
    env["MYSQL_PWD"] = engine.url.password
    subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            "-e",
            "MYSQL_PWD",
            container,
            "mysql",
            "-u",
            engine.url.username,
            "--binary-mode",
            engine.url.database,
        ],
        input=path.read_bytes(),
        env=env,
        capture_output=True,
        check=True,
    )


def target_contract_snapshot(connection):
    inspector = inspect(connection)
    result = {}
    for name in sorted(inspector.get_table_names()):
        result[name] = {
            "columns": [
                (c["name"], str(c["type"]), c["nullable"], c["default"], c.get("computed"))
                for c in sorted(inspector.get_columns(name), key=lambda c: c["name"])
            ],
            "pk": inspector.get_pk_constraint(name),
            "indexes": sorted(inspector.get_indexes(name), key=lambda x: x["name"]),
            "foreign_keys": sorted(inspector.get_foreign_keys(name), key=lambda x: x["name"]),
            "checks": sorted(inspector.get_check_constraints(name), key=lambda x: x["name"]),
        }
        # Inspector omits enforcement; a disabled CHECK is not the same target contract.
        result[name]["enforced"] = list(
            connection.execute(
                text(
                    "SELECT constraint_name,enforced FROM information_schema.table_constraints "
                    "WHERE table_schema=DATABASE() AND table_name=:table "
                    "AND constraint_type='CHECK' "
                    "ORDER BY constraint_name"
                ),
                {"table": name},
            ).tuples()
        )
        for foreign in result[name]["foreign_keys"]:
            foreign.pop("referred_schema", None)
    return result


def test_apply_preserves_history_and_matches_fresh_target_with_real_dump(upgrade_engine, tmp_path):
    manifest, backup = tmp_path / "preview.json", tmp_path / "backup.sql"
    assert cli(upgrade_engine, "--preview", "--output", manifest).returncode == 0
    preview = json.loads(manifest.read_text(encoding="utf-8"))
    mysql_dump(upgrade_engine, backup)
    args = ("--expected-database", preview["database"], "--manifest", manifest)
    before_result = cli(upgrade_engine, "--verify", *args)
    assert before_result.returncode == 0, before_result.stdout
    before = json.loads(before_result.stdout)
    applied = cli(upgrade_engine, "--apply", *args, "--backup-file", backup)
    assert applied.returncode == 0, applied.stdout
    result = json.loads(applied.stdout)
    stages = json.loads(Path(result["stage_file"]).read_text(encoding="utf-8"))
    assert stages["phase"] == "complete"
    assert stages["backup_sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    after_result = cli(upgrade_engine, "--verify", *args)
    assert after_result.returncode == 0, after_result.stdout
    after = json.loads(after_result.stdout)
    assert after["preserved_fingerprints"] == before["preserved_fingerprints"]
    assert after["standard_project_ids"] == before["standard_project_ids"]
    assert after["active_workspace_invariant_violations"] == 0
    assert after["legacy_retryable_sources"] == 0
    with closing(isolated_mysql_database()) as databases:
        fresh = next(databases)
        with fresh.connect() as fresh_connection, upgrade_engine.connect() as migrated:
            assert target_contract_snapshot(migrated) == target_contract_snapshot(fresh_connection)
            assert migrated.scalar(text("SELECT COUNT(*) FROM episodes")) == 0
            assert migrated.scalar(text("SELECT COUNT(*) FROM project_workspaces")) == 1
            assert (
                migrated.scalar(text("SELECT source_id FROM generation_batch_items WHERE id=801"))
                == 120
            )
            assert (
                migrated.scalar(text("SELECT name FROM generation_batch_items WHERE id=801"))
                == "frozen asset"
            )


def test_mysql_dump_restores_all_original_rows_and_schema(upgrade_engine, tmp_path):
    from scripts.workbench_migration import fingerprint, read_snapshot

    backup = tmp_path / "restorable.sql"
    container = mysql_dump(upgrade_engine, backup)
    with upgrade_engine.connect() as connection:
        snapshot = read_snapshot(connection)
        expected_rows = fingerprint(snapshot.rows)
        expected_contract = target_contract_snapshot(connection)
    with closing(isolated_mysql_database(schema_path=SCHEMA)) as databases:
        restored = next(databases)
        restore_dump(restored, backup, container)
        with restored.connect() as connection:
            assert fingerprint(read_snapshot(connection).rows) == expected_rows
            assert target_contract_snapshot(connection) == expected_contract


def test_apply_failure_keeps_committed_phase_and_real_backup_restores_it(
    upgrade_engine, tmp_path, monkeypatch
):
    import scripts.workbench_migration as migration

    backup, stage = tmp_path / "backup.sql", tmp_path / "stage.json"
    container = mysql_dump(upgrade_engine, backup)
    failing_sql = tmp_path / "fail.sql"
    failing_sql.write_text(
        "ALTER TABLE assets DROP FOREIGN KEY fk_assets_current_version;\n"
        "ALTER TABLE task17_nonexistent_table ADD COLUMN broken INT;\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(migration, "MIGRATION_SQL", failing_sql)
    with upgrade_engine.connect() as connection:
        expected_rows = migration.fingerprint(migration.read_snapshot(connection).rows)
        expected_schema = target_contract_snapshot(connection)
        manifest = migration.inspect_legacy(connection)
        connection.rollback()
        with pytest.raises(migration.MigrationFailed):
            migration.apply_migration(connection, manifest, backup, stage)
        failed = json.loads(stage.read_text(encoding="utf-8"))
        assert failed["phase"] == "failed"
        assert failed["failed_phase"] == "ddl"
        assert failed["statement_index"] == 1
        assert failed["backup_sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
        assert connection.scalar(text("SELECT COUNT(*) FROM assets")) == 0
        assert (
            migration.preserved_fingerprints(migration.read_snapshot(connection))
            == manifest["preserved_fingerprints"]
        )
        assert target_contract_snapshot(connection) != expected_schema
    restore_dump(upgrade_engine, backup, container)
    with upgrade_engine.connect() as connection:
        assert migration.fingerprint(migration.read_snapshot(connection).rows) == expected_rows
        assert target_contract_snapshot(connection) == expected_schema


def test_apply_rejects_placeholder_backup_before_any_deletion(upgrade_engine, tmp_path):
    manifest, backup = tmp_path / "manifest.json", tmp_path / "placeholder.sql"
    with upgrade_engine.connect() as connection:
        preview = inspect_legacy(connection)
        before = preserved_fingerprint(connection)
    manifest.write_text(json.dumps(preview), encoding="utf-8")
    backup.write_text("-- isolated fixture only", encoding="utf-8")
    result = cli(
        upgrade_engine,
        "--apply",
        "--expected-database",
        preview["database"],
        "--manifest",
        manifest,
        "--backup-file",
        backup,
    )
    assert result.returncode != 0
    with upgrade_engine.connect() as connection:
        assert preserved_fingerprint(connection) == before
