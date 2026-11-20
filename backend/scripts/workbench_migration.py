"""Offline workbench migration: exact preview, preservation verification and explicit apply.

Only the approved ordinary creation graph is cleared. Raw execution history,
project identities, account/configuration, personal/canvas resources and all
shared media remain. MySQL DDL recovery requires the external SQL backup.
"""

import argparse
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from short_drama.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
MIGRATION_SQL = (
    ROOT / "docs/database/migrations/2026-11-11-workbench-domain/001-workbench-domain.sql"
)
STAGE_DIRECTORY = ROOT / ".runtime/workbench-migration"

LEGACY_SCHEMA = (
    Path(__file__).resolve().parents[1] / "tests/fixtures/workbench_legacy/schema.mysql8.sql"
)

# (owning column, owning table), in parent-before-child order. Other FKs are
# dependencies to check, never permission to extend the cleanup graph.
OWNERS = {
    "project_story_settings": (("project_id", "projects"),),
    "project_scripts": (("project_id", "projects"),),
    "assets": (("project_id", "projects"),),
    "shot_scripts": (("project_id", "projects"),),
    "user_creation_drafts": (("project_id", "projects"),),
    "project_assemblies": (("project_id", "projects"),),
    "project_sound_modes": (("project_id", "projects"),),
    "project_voice_defaults": (("project_id", "projects"),),
    "agent_artifacts": (("project_id", "projects"),),
    "project_script_revisions": (("script_id", "project_scripts"),),
    "asset_image_candidates": (("asset_id", "assets"),),
    "asset_versions": (("asset_id", "assets"),),
    "asset_version_media_references": (("version_id", "asset_versions"),),
    "shot_assets": (("shot_id", "shot_scripts"),),
    "script_shot_records": (("shot_id", "shot_scripts"),),
    "shot_images": (("shot_id", "shot_scripts"),),
    "shot_videos": (("shot_id", "shot_scripts"),),
    "media_recycle_bin": (("shot_id", "shot_scripts"),),
    "character_voices": (("asset_id", "assets"),),
    "shot_dialogues": (("shot_id", "shot_scripts"),),
    "image_groups": (("asset_id", "assets"), ("shot_id", "shot_scripts")),
    "image_group_items": (("group_id", "image_groups"),),
    "image_operations": (("item_id", "image_group_items"),),
    "project_assembly_clips": (("assembly_id", "project_assemblies"),),
    "project_render_jobs": (("assembly_id", "project_assemblies"),),
    "project_sounds": (("assembly_id", "project_assemblies"),),
    "sound_media_references": (("assembly_id", "project_assemblies"),),
}

# Source-checked contracts: dao/generations/runtime/tasks.py:source_conditions,
# service/generations/batches/{preflight,admission}.py, creation/drafts/drafts.py,
# schemas/assistant/conversations/engine.py, agent/native/{sources,tasks}.py,
# service/assistant/operations/{artifact,media_settlement}.py and media/imports/resources.py.
REFERENCE_TARGETS = {
    "asset_id": "assets",
    "character_id": "assets",
    "target_asset_id": "assets",
    "shot_id": "shot_scripts",
    "target_shot_id": "shot_scripts",
    "script_id": "project_scripts",
    "parent_script_id": "project_scripts",
    "artifact_id": "agent_artifacts",
    "group_id": "image_groups",
    "image_group_id": "image_groups",
    "item_id": "image_group_items",
    "image_slot_id": "image_group_items",
    "version_id": "asset_versions",
    "current_version_id": "asset_versions",
    "assembly_id": "project_assemblies",
}
SCENE_TARGETS = {
    "asset_image": "assets",
    "character_voice_design": "assets",
    "shot_image": "shot_scripts",
    "shot_video": "shot_scripts",
    "dialogue_audio": "shot_scripts",
    "dialogue_extract": "shot_scripts",
    "script_shots": "project_scripts",
    "script_assets": "project_scripts",
}
SUBJECT_TARGETS = {"asset": "assets", "shot": "shot_scripts", "script": "project_scripts"}
HISTORY_TABLES = frozenset(
    {
        "async_tasks",
        "ai_generation_records",
        "generation_batches",
        "generation_batch_items",
        "audit_events",
        "business_tool_invocations",
        "agent_conversations",
        "agent_conversation_summaries",
        "agent_messages",
        "agent_tasks",
        "agent_runs",
        "agent_turns",
        "agent_tool_calls",
        "agent_operations",
        "agent_batch_undos",
        "agent_media_requests",
        "agent_task_controls",
        "agent_task_inputs",
        "agent_events",
        "agent_discussion_revisions",
        "agent_graph_checkpoints",
        "agent_graph_writes",
        "agent_memory_jobs",
        "agent_memory_sources",
        "agent_memory_revisions",
    }
)
# These non-FK identifiers refer to retained identities/execution/media or opaque
# provider/client keys, not creation objects. In particular canvas deletion.asset_id
# means media_assets.id (service/canvas/generation/generation_media_cleanup.py).
NON_CREATION_IDS = frozenset(
    {
        "project_id",
        "owner_user_id",
        "scope_user_id",
        "user_id",
        "actor_user_id",
        "model_id",
        "model_config_id",
        "config_id",
        "media_id",
        "source_media_id",
        "result_media_id",
        "mask_media_id",
        "first_frame_media_id",
        "output_media_id",
        "binary_id",
        "source_binary_id",
        "task_id",
        "generation_task_id",
        "async_task_id",
        "record_id",
        "media_asset_id",
        "batch_id",
        "retry_of_id",
        "conversation_id",
        "run_id",
        "scope_id",
        "turn_id",
        "tool_call_id",
        "operation_id",
        "requested_after_operation_id",
        "applied_after_operation_id",
        "request_id",
        "token_id",
        "provider_task_id",
        "provider_call_id",
        "provider_response_id",
        "checkpoint_id",
        "parent_id",
        "client_operation_id",
        "sandbox_id",
        "preset_id",
        "resource_id",
        "source_resource_id",
        "target_resource_id",
        "original_resource_id",
        "reserved_resource_id",
        "upload_id",
    }
)


@dataclass
class LegacySnapshot:
    columns: dict
    keys: dict
    foreign_keys: dict
    rows: dict
    ddl: dict

    def key(self, table, row):
        return tuple(row[name] for name in self.keys[table])

    def primary_key(self, table, row):
        return {name: row[name] for name in self.keys[table]}


def encode_value(value):
    if isinstance(value, bytes):
        return {"$bytes_sha256": hashlib.sha256(value).hexdigest(), "length": len(value)}
    if isinstance(value, (datetime, date)):
        return {"$datetime": value.isoformat()}
    if isinstance(value, Decimal):
        return {"$decimal": str(value)}
    raise TypeError(type(value).__name__)


def serialized(value):
    return json.dumps(value, default=encode_value, ensure_ascii=False, sort_keys=True)


def fingerprint(value):
    return hashlib.sha256(serialized(value).encode()).hexdigest()


def quote(name):
    return "`" + name.replace("`", "``") + "`"


def inspect_legacy(connection):
    snapshot = read_snapshot(connection)
    blockers = schema_blockers(snapshot)
    projects = [r for r in snapshot.rows.get("projects", []) if r["workspace_mode"] == "standard"]
    project_ids = sorted(r["id"] for r in projects)
    selected, ownership = select_creation_rows(snapshot, set(project_ids), blockers)
    check_foreign_dependencies(snapshot, selected, ownership, blockers)
    historical = inspect_sources(snapshot, selected, set(project_ids), blockers)
    return {
        "database": connection.scalar(text("SELECT DATABASE()")),
        "schema_digest": fingerprint(snapshot.ddl),
        "target_schema_digest": target_schema_digest(),
        "migration_digest": hashlib.sha256(MIGRATION_SQL.read_bytes()).hexdigest(),
        "preserved_fingerprints": preserved_fingerprints(snapshot),
        "project_ids": project_ids,
        "delete_rows": {
            name: row_manifest(snapshot, name, selected[name]) for name in sorted(selected)
        },
        "preserved": {
            name: row_manifest(snapshot, name, selected.get(name, set()), exclude=True)
            for name in sorted(snapshot.rows)
        },
        "historical_sources": dict(sorted(historical.items())),
        "blockers": blockers,
    }


def read_snapshot(connection):
    names = (
        connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE() "
                "AND table_type='BASE TABLE' ORDER BY table_name"
            )
        )
        .scalars()
        .all()
    )
    columns, keys, foreign = defaultdict(dict), defaultdict(list), defaultdict(list)
    for table_name, column_name, data_type in connection.execute(
        text(
            "SELECT table_name,column_name,data_type FROM information_schema.columns "
            "WHERE table_schema=DATABASE() ORDER BY table_name,ordinal_position"
        )
    ):
        columns[table_name][column_name] = data_type
    groups = {}
    for (
        table_name,
        constraint_name,
        column_name,
        target_schema,
        target,
        remote,
    ) in connection.execute(
        text(
            "SELECT table_name,constraint_name,column_name,referenced_table_schema,"
            "referenced_table_name,referenced_column_name FROM information_schema.key_column_usage "
            "WHERE table_schema=DATABASE() ORDER BY table_name,constraint_name,ordinal_position"
        )
    ):
        if constraint_name == "PRIMARY":
            keys[table_name].append(column_name)
        if target:
            identity = (table_name, constraint_name)
            item = groups.setdefault(
                identity,
                {
                    "name": constraint_name,
                    "columns": [],
                    "target": target,
                    "target_schema": target_schema,
                    "remote": [],
                },
            )
            item["columns"].append(column_name)
            item["remote"].append(remote)
    for (name, _), item in groups.items():
        foreign[name].append(item)
    rows, ddl = {}, {}
    for name in names:
        order = ",".join(quote(c) for c in keys[name])
        query = f"SELECT * FROM {quote(name)}" + (f" ORDER BY {order}" if order else "")
        rows[name] = [dict(row) for row in connection.execute(text(query)).mappings()]
        for row in rows[name]:
            for column, kind in columns[name].items():
                if kind == "json" and isinstance(row[column], str):
                    row[column] = json.loads(row[column])
        ddl[name] = connection.exec_driver_sql(f"SHOW CREATE TABLE {quote(name)}").one()[1]
    return LegacySnapshot(dict(columns), dict(keys), dict(foreign), rows, ddl)


def legacy_contract():
    source = LEGACY_SCHEMA.read_text(encoding="utf-8")
    columns, foreign = {}, defaultdict(set)
    pattern = r"CREATE TABLE `(\w+)` \(\n(.*?)\n\) "
    for match in re.finditer(pattern, source, re.DOTALL):
        name, body = match.groups()
        columns[name] = set(re.findall(r"^  `(\w+)` ", body, re.MULTILINE))
        foreign[name].update(foreign_signatures(body))
    for name, body in re.findall(r"ALTER TABLE `(\w+)` (.*?);", source, re.DOTALL):
        foreign[name].update(foreign_signatures(body))
    # SQLAlchemy's deferred ALTER uses unquoted table names.
    for name, body in re.findall(r"ALTER TABLE (\w+) (.*?);", source, re.DOTALL):
        foreign[name].update(foreign_signatures(body))
    return columns, foreign


def foreign_signatures(source):
    for local, target, remote in re.findall(
        r"FOREIGN KEY\s*\(([^)]+)\) REFERENCES `?(\w+)`? \(([^)]+)\)", source
    ):
        yield (
            tuple(c.strip(" `") for c in local.split(",")),
            target,
            tuple(c.strip(" `") for c in remote.split(",")),
        )


def schema_blockers(snapshot):
    expected, known_foreign = legacy_contract()
    blockers = []
    for name in sorted(set(expected) | set(snapshot.rows)):
        if name not in expected or name not in snapshot.rows:
            blockers.append(
                {
                    "code": "unknown_table" if name not in expected else "missing_table",
                    "table": name,
                }
            )
            continue
        if set(snapshot.columns[name]) != expected[name]:
            blockers.append(
                {
                    "code": "unreviewed_columns",
                    "table": name,
                    "columns": sorted(set(snapshot.columns[name]) ^ expected[name]),
                }
            )
        actual = {
            (tuple(f["columns"]), f["target"], tuple(f["remote"]))
            for f in snapshot.foreign_keys.get(name, [])
        }
        if actual != known_foreign[name]:
            blockers.append({"code": "unreviewed_foreign_keys", "table": name})
        if not snapshot.keys.get(name):
            blockers.append({"code": "missing_primary_key", "table": name})
    return blockers


def owner_references(snapshot, ownership, table):
    result = []
    for column, target in OWNERS[table]:
        for foreign in snapshot.foreign_keys.get(table, []):
            if foreign["target"] == target and column in foreign["columns"]:
                parents = {
                    tuple(row[c] for c in foreign["remote"]): ownership.get(target, {}).get(
                        snapshot.key(target, row)
                    )
                    for row in snapshot.rows.get(target, [])
                }
                result.append((foreign["columns"], parents))
    return result


def select_creation_rows(snapshot, project_ids, blockers):
    ownership = {
        "projects": {
            snapshot.key("projects", r): r["id"] for r in snapshot.rows.get("projects", [])
        }
    }
    selected = {}
    for table in OWNERS:
        if table not in snapshot.rows:
            continue
        selected[table], ownership[table] = set(), {}
        references = owner_references(snapshot, ownership, table)
        for row in snapshot.rows[table]:
            owners = {
                parents.get(tuple(row[c] for c in columns))
                for columns, parents in references
                if all(row[c] is not None for c in columns)
            }
            project = next(iter(owners)) if len(owners) == 1 else None
            valid = (
                project is not None
                and row.get("project_id", project) == project
                and row.get("scope_user_id") is None
            )
            if not valid or project not in project_ids:
                blockers.append(
                    {
                        "code": "owner_mismatch" if not valid else "outside_authorized_graph",
                        "table": table,
                        "primary_key": snapshot.primary_key(table, row),
                    }
                )
                continue
            key = snapshot.key(table, row)
            selected[table].add(key)
            ownership[table][key] = project
    return selected, ownership


def check_foreign_dependencies(snapshot, selected, ownership, blockers):
    for table, foreign_keys in snapshot.foreign_keys.items():
        for foreign in foreign_keys:
            target = foreign["target"]
            removed = {
                tuple(row[c] for c in foreign["remote"]): row
                for row in snapshot.rows.get(target, [])
                if snapshot.key(target, row) in selected.get(target, set())
            }
            for row in snapshot.rows[table]:
                parent = removed.get(tuple(row[c] for c in foreign["columns"]))
                if parent is None:
                    continue
                key = snapshot.key(table, row)
                if key not in selected.get(table, set()):
                    blockers.append(
                        {
                            "code": "preserved_foreign_dependency",
                            "table": table,
                            "primary_key": snapshot.primary_key(table, row),
                            "constraint": foreign["name"],
                            "target_table": target,
                            "target_primary_key": snapshot.primary_key(target, parent),
                        }
                    )
                elif ownership[table][key] != ownership[target][snapshot.key(target, parent)]:
                    blockers.append(
                        {
                            "code": "cross_project_reference",
                            "table": table,
                            "primary_key": snapshot.primary_key(table, row),
                            "constraint": foreign["name"],
                        }
                    )


def row_manifest(snapshot, table, selected, *, exclude=False):
    rows = [r for r in snapshot.rows[table] if (snapshot.key(table, r) not in selected) == exclude]
    rows.sort(key=lambda row: snapshot.key(table, row))
    return {
        "count": len(rows),
        "primary_keys": [snapshot.primary_key(table, row) for row in rows],
        "sha256": fingerprint(rows),
    }


def json_candidates(value, result_targets, path="$", context=None):
    """Discover structured ID candidates, not arbitrary numbers embedded in prose."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield from json_candidates(child, result_targets, f"{path}.{key}", value)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from json_candidates(child, result_targets, f"{path}[{index}]", context)
    elif context is not None:
        field = re.sub(r"\[\d+\]", "", path).rsplit(".", 1)[-1]
        if field.endswith("_ids"):
            field = field[:-1]
        if field.endswith("_id") or field in {"id", "ids"}:
            target = REFERENCE_TARGETS.get(field)
            if field == "source_id":
                target = SCENE_TARGETS.get(context.get("scene") or context.get("source_scene"))
            elif field == "id":
                target = SUBJECT_TARGETS.get(context.get("type") or context.get("kind"))
                if re.search(r"\.allowed_assets\[\d+\]\.id$", path):
                    target = "assets"
                elif re.search(r"\.allowed_shots\[\d+\]\.id$", path):
                    target = "shot_scripts"
            elif field == "ids":
                target = result_targets.get((str(context.get("operation_id")), str(value)))
            yield path, field, value, target


def scalar_candidates(snapshot, table, row):
    if table == "projects":
        yield "editing_script_id", row.get("editing_script_id"), "project_scripts"
    elif table == "generation_batch_items":
        batch = next(r for r in snapshot.rows["generation_batches"] if r["id"] == row["batch_id"])
        yield "source_id", row["source_id"], SCENE_TARGETS.get(batch["scene"])
    elif table == "agent_conversations":
        yield "subject_id", row.get("subject_id"), SUBJECT_TARGETS.get(row.get("subject_type"))
    elif table == "audit_events":
        kind = row.get("object_type")
        yield (
            "object_id",
            row.get("object_id"),
            kind if kind in OWNERS else SUBJECT_TARGETS.get(kind),
        )
    foreign_columns = {c for f in snapshot.foreign_keys.get(table, []) for c in f["columns"]}
    special = {"editing_script_id", "source_id", "subject_id", "object_id"}
    for column, value in row.items():
        if (
            column.endswith("_id")
            and column not in foreign_columns | special | NON_CREATION_IDS
            and column not in snapshot.keys[table]
        ):
            target = REFERENCE_TARGETS.get(column)
            if table == "canvas_generation_media_deletions" and column == "asset_id":
                target = "media_assets"
            yield column, value, target


def inspect_sources(snapshot, selected, project_ids, blockers):
    removed = defaultdict(dict)
    for table, keys in selected.items():
        for row in snapshot.rows[table]:
            if len(snapshot.keys[table]) == 1 and snapshot.key(table, row) in keys:
                removed[table][str(row[snapshot.keys[table][0]])] = snapshot.primary_key(table, row)
    # read_task_results' bare ids are typed by the referenced operation's frozen
    # result_refs (agent/context/standard_results.py), never by numeric coincidence.
    result_targets = {
        (str(row["id"]), str(ref.get("id"))): SUBJECT_TARGETS.get(ref.get("kind"))
        for row in snapshot.rows.get("agent_operations", [])
        for ref in row["result_refs"]
        if isinstance(ref, dict)
    }
    historical = defaultdict(list)
    for table, rows in snapshot.rows.items():
        for row in rows:
            if snapshot.key(table, row) in selected.get(table, set()):
                continue
            key = snapshot.primary_key(table, row)
            if table in {"async_tasks", "generation_batches"} and row["project_id"] in project_ids:
                historical[table].append(
                    {
                        "primary_key": key,
                        "column": "project_id",
                        "target_table": "projects",
                        "source_id": row["project_id"],
                    }
                )
            for column, value, target in scalar_candidates(snapshot, table, row):
                classify_reference(table, key, column, value, target, removed, historical, blockers)
            for column, kind in snapshot.columns[table].items():
                if kind == "json":
                    for path, field, value, target in json_candidates(row[column], result_targets):
                        # Media/provider/execution IDs are independent of the creation graph.
                        if field not in NON_CREATION_IDS:
                            classify_reference(
                                table,
                                key,
                                f"{column}{path}",
                                value,
                                target,
                                removed,
                                historical,
                                blockers,
                            )
    return historical


def classify_reference(table, key, path, value, target, removed, historical, blockers):
    targets = [target] if target else sorted(removed)
    for candidate in targets:
        primary_key = removed.get(candidate, {}).get(str(value))
        if primary_key is None:
            continue
        entry = {
            "primary_key": key,
            "column": path,
            "target_table": candidate,
            "target_primary_key": primary_key,
        }
        if target and (
            table in HISTORY_TABLES or (table == "projects" and path == "editing_script_id")
        ):
            historical[table].append(entry)
        else:
            blockers.append({"code": "unreviewed_reference", "table": table, **entry})


def target_schema_digest():
    source = ROOT / "docs/database/schema/schema.mysql8.sql"
    return hashlib.sha256(source.read_bytes()).hexdigest()


def preserved_fingerprints(snapshot):
    # Creation tables must be entirely authorized for cleanup. Projects retain
    # identity/audit/version; only their retired fields/current pointer change.
    result = {}
    for table, rows in snapshot.rows.items():
        if table in OWNERS or table in {
            "project_workspaces",
            "workspace_settings",
            "story_documents",
            "episodes",
            "episode_script_revisions",
            "subjects",
        }:
            continue
        if table == "projects":
            rows = [
                {
                    k: v
                    for k, v in row.items()
                    if k
                    not in {
                        "editing_script_id",
                        "content_version",
                        "storyboard_version",
                        "active_workspace_id",
                    }
                }
                for row in rows
            ]
        result[table] = fingerprint(rows)
    return dict(sorted(result.items()))


def legacy_retryable_sources(snapshot, manifest):
    from short_drama.service.generations.admission.project_scope import WORKSPACE_SCENES

    legacy_records = {
        tuple(entry["primary_key"].values())
        for entry in manifest["historical_sources"].get("ai_generation_records", [])
    }
    retryable = 0
    for row in snapshot.rows.get("ai_generation_records", []):
        if snapshot.key("ai_generation_records", row) not in legacy_records:
            continue
        source = (row["request_data"] or {}).get("source") or {}
        scene = source.get("scene")
        if scene not in WORKSPACE_SCENES:
            continue
        keys = ["project_id", "workspace_id", "row_version"]
        if scene in {"script_shots", "script_rewrite", "shot_image", "shot_video"}:
            keys.append("episode_id")
        if any(source.get(key) is None for key in keys):
            continue
        table, key = (
            ("assets", "asset_id")
            if scene in {"asset_image", "character_voice_design"}
            else ("shot_scripts", "shot_id")
            if scene in {"shot_image", "shot_video"}
            else ("episodes", "episode_id")
            if scene in {"script_shots", "script_rewrite"}
            else ("project_assemblies", "assembly_id")
        )
        retryable += any(
            str(target.get("id")) == str(source.get(key))
            and str(target.get("workspace_id")) == str(source["workspace_id"])
            for target in snapshot.rows.get(table, [])
        )
    return retryable


def verification(connection, manifest):
    snapshot = read_snapshot(connection)
    projects = sorted(
        r["id"] for r in snapshot.rows["projects"] if r["workspace_mode"] == "standard"
    )
    workspaces = {r["id"]: r for r in snapshot.rows.get("project_workspaces", [])}
    invalid = sum(
        1
        for row in snapshot.rows["projects"]
        if row["workspace_mode"] == "standard"
        and (
            row.get("active_workspace_id") not in workspaces
            or workspaces[row["active_workspace_id"]]["project_id"] != row["id"]
            or workspaces[row["active_workspace_id"]]["archived_at"] is not None
            or workspaces[row["active_workspace_id"]]["deleted_at"] is not None
        )
    )
    preserved = preserved_fingerprints(snapshot)
    if preserved != manifest["preserved_fingerprints"] or projects != manifest["project_ids"]:
        raise ValueError("preserved_data_mismatch")
    return {
        "status": "verified",
        "database": manifest["database"],
        "preserved_fingerprints": preserved,
        "standard_project_ids": projects,
        "active_workspace_invariant_violations": invalid,
        "legacy_retryable_sources": legacy_retryable_sources(snapshot, manifest),
    }


def execution_rejection(args, preview):
    if preview["database"] != args.expected_database:
        return "database_mismatch"
    if preview["blockers"]:
        return "migration_blocked"
    if args.apply and (not args.backup_file.is_file() or args.backup_file.stat().st_size == 0):
        return "backup_missing_or_empty"
    if not args.manifest.is_file():
        return "manifest_missing"
    if json.loads(args.manifest.read_text(encoding="utf-8")) != preview:
        return "manifest_mismatch"
    return None


class MigrationFailed(RuntimeError):
    def __init__(self, stage_file):
        self.stage_file = stage_file
        super().__init__("migration_failed_restore_backup")


def check_backup(path, manifest):
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("backup_missing_or_empty")
    content = path.read_bytes()
    source = content.decode("utf-8")
    tables = set(re.findall(r"CREATE TABLE `([a-zA-Z0-9_]+)`", source))
    if (
        not source.startswith("-- MySQL dump")
        or not re.search(
            r"-- Host:.*?Database: " + re.escape(manifest["database"]) + r"(?:\r?\n|\s*$)", source
        )
        or "-- Dump completed on " not in source
        or tables != set(manifest["preserved"])
    ):
        raise ValueError("backup_not_complete_for_preview_database")
    return hashlib.sha256(content).hexdigest()


def write_stage(path, stage, phase, **changes):
    stage.update(phase=phase, **changes)
    path.write_text(json.dumps(stage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def clear_creation_rows(connection, manifest):
    for project_id in manifest["project_ids"]:
        connection.execute(
            text("SELECT id FROM projects WHERE id=:id FOR UPDATE"), {"id": project_id}
        )
    if inspect_legacy(connection) != manifest:
        raise ValueError("manifest_mismatch")
    for entry in manifest["delete_rows"]["assets"]["primary_keys"]:
        connection.execute(text("UPDATE assets SET current_version_id=NULL WHERE id=:id"), entry)
    for project_id in manifest["project_ids"]:
        connection.execute(
            text("UPDATE projects SET editing_script_id=NULL WHERE id=:id"), {"id": project_id}
        )
    for table in reversed(OWNERS):
        for key in manifest["delete_rows"][table]["primary_keys"]:
            where = " AND ".join(f"{quote(column)}=:{column}" for column in key)
            deleted = connection.execute(text(f"DELETE FROM {quote(table)} WHERE {where}"), key)
            if deleted.rowcount != 1:
                raise ValueError("delete_manifest_mismatch")
    for table in OWNERS:
        if connection.scalar(text(f"SELECT COUNT(*) FROM {quote(table)}")):
            raise ValueError("creation_table_has_preserved_rows")


def initialize_workspaces(connection, project_ids):
    from short_drama.domain import Project
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService

    with Session(bind=connection, expire_on_commit=False) as session, session.begin():
        service = WorkspaceService(session)
        for project_id in project_ids:
            project = session.get(Project, project_id, with_for_update=True)
            service.initialize_locked(project)


def apply_migration(connection, manifest, backup_file, stage_file):
    backup_sha256 = check_backup(backup_file, manifest)
    stage_file.parent.mkdir(parents=True, exist_ok=True)
    stage = {
        "database": manifest["database"],
        "schema_digest": manifest["schema_digest"],
        "target_schema_digest": manifest["target_schema_digest"],
        "migration_digest": manifest["migration_digest"],
        "manifest_sha256": fingerprint(manifest),
        "backup_file": str(backup_file.resolve()),
        "backup_sha256": backup_sha256,
        "recovery": (
            "Stop writers; restore this complete SQL dump before retrying. "
            "MySQL DDL is not transactionally rolled back."
        ),
    }
    write_stage(stage_file, stage, "validated")
    try:
        clear_creation_rows(connection, manifest)
        connection.commit()
        write_stage(stage_file, stage, "creation_data_committed")
        source = re.sub(r"(?m)^\s*--.*$", "", MIGRATION_SQL.read_text(encoding="utf-8"))
        statements = [statement.strip() for statement in source.split(";") if statement.strip()]
        for index, statement in enumerate(statements):
            write_stage(stage_file, stage, "ddl", statement_index=index)
            connection.exec_driver_sql(statement)
            connection.commit()
        write_stage(stage_file, stage, "ddl_complete")
        initialize_workspaces(connection, manifest["project_ids"])
        connection.commit()
        result = verification(connection, manifest)
        if result["active_workspace_invariant_violations"] or result["legacy_retryable_sources"]:
            raise ValueError("post_migration_invariant_failed")
        write_stage(stage_file, stage, "complete", verification=result)
        return {**result, "status": "applied", "stage_file": str(stage_file)}
    except Exception as error:
        connection.rollback()  # Only the current DML transaction; prior DDL remains committed.
        write_stage(stage_file, stage, "failed", failed_phase=stage["phase"])
        raise MigrationFailed(stage_file) from error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--preview", action="store_true")
    modes.add_argument("--verify", action="store_true")
    modes.add_argument("--apply", action="store_true")
    parser.add_argument("--output", type=Path, default=STAGE_DIRECTORY / "preview.json")
    parser.add_argument("--expected-database")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--backup-file", type=Path)
    args = parser.parse_args(argv)
    execution = args.verify or args.apply
    if (
        execution
        and not (args.expected_database and args.manifest)
        or args.apply
        and not args.backup_file
    ):
        print(
            json.dumps(
                {
                    "status": "refused",
                    "code": "execution_requires_database_manifest_and_apply_backup",
                }
            )
        )
        return 2
    engine = create_engine(Settings().database_url, hide_parameters=True)
    try:
        with engine.connect() as connection:
            database = connection.scalar(text("SELECT DATABASE()"))
            if execution and database != args.expected_database:
                print(json.dumps({"status": "refused", "code": "database_mismatch"}))
                return 2
            connection.rollback()
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            connection.exec_driver_sql("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            if args.verify and "project_workspaces" in inspect(connection).get_table_names():
                manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
                if (
                    manifest["database"] != database
                    or manifest["target_schema_digest"] != target_schema_digest()
                ):
                    raise ValueError("manifest_mismatch")
                result = verification(connection, manifest)
                if (
                    result["active_workspace_invariant_violations"]
                    or result["legacy_retryable_sources"]
                ):
                    raise ValueError("post_migration_invariant_failed")
            else:
                preview = inspect_legacy(connection)
                if execution:
                    rejection = execution_rejection(args, preview)
                    if rejection:
                        print(json.dumps({"status": "refused", "code": rejection}))
                        return 2
                    if args.apply:
                        connection.rollback()
                        stage_file = STAGE_DIRECTORY / f"{database}-{uuid4().hex}.json"
                        result = apply_migration(connection, preview, args.backup_file, stage_file)
                    else:
                        result = verification(connection, preview)
                else:
                    args.output.parent.mkdir(parents=True, exist_ok=True)
                    args.output.write_text(
                        json.dumps(preview, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )
                    result = {
                        "status": "preview",
                        "database": preview["database"],
                        "projects": len(preview["project_ids"]),
                        "delete_rows": sum(r["count"] for r in preview["delete_rows"].values()),
                        "blockers": len(preview["blockers"]),
                    }
                    if preview["blockers"]:
                        print(json.dumps(result))
                        return 1
            connection.rollback()
        print(json.dumps(result))
        return 0
    except MigrationFailed as error:
        print(
            json.dumps(
                {"status": "failed", "code": str(error), "stage_file": str(error.stage_file)}
            )
        )
        return 2
    except (SQLAlchemyError, OSError, ValueError):
        # Never print credentials, opaque request contents or raw driver errors.
        print(json.dumps({"status": "refused", "code": "inspection_or_manifest_failed"}))
        return 2
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
