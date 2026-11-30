"""Freeze the requested deliverables before writing; judge them from native state."""

import re
from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
from itertools import chain

from sqlalchemy import select

from short_drama.agent.context.business_scope import assistant_invocation_locked
from short_drama.agent.context.delegation_results import visible_business_outputs_locked
from short_drama.agent.skill.delivery import required_skills, skill_delivery
from short_drama.agent.task.events import task_event
from short_drama.agent.tools.contracts import STANDARD_TOOL
from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.core.time import utcnow
from short_drama.dao.assistant.tasks.task import AgentTaskDAO
from short_drama.dao.creation.assets.management.library import AssetLibraryDAO
from short_drama.dao.creation.drafts.drafts import UserCreationDraftDAO
from short_drama.dao.creation.storyboard.management.storyboard import ProjectStoryboardDAO
from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
from short_drama.domain.assistant.execution.models import AgentToolCall, AgentTurn
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.schemas.creation.workspaces.changes import workbench_key, workbench_resource_key
from short_drama.service.assistant.operations.authorization import (
    require_assistant_capability_locked,
)
from short_drama.service.assistant.operations.invocation import _invocation_context
from short_drama.service.creation.workspaces.access import require_workspace

DELIVERY_STEP = "核对原生交付"


def model_plan_steps(steps):
    return [step for step in steps if step["title"] != DELIVERY_STEP]


def current_delivery(task):
    record = task.plan.get("standard_delivery")
    if (
        record
        and record["target"] == task.execution_target
        and record["input_revision"] == task.applied_input_revision
    ):
        return record
    return None


def freeze_delivery(task, operation, delivery):
    previous = current_delivery(task)
    if delivery is None:
        return previous
    target = task.execution_target or {}
    if target.get("mode") != "standard" or (
        delivery.episode_id and target.get("episode_id") not in (None, str(delivery.episode_id))
    ):
        raise WorkflowError("business_workspace_scope", "交付清单必须属于当前短剧工作台和分集", 403)
    values = delivery.model_dump(mode="json")
    if previous:
        if previous["values"] != values:
            raise WorkflowError(
                "standard_delivery_frozen", "本轮交付范围已锁定；只更新进度，不删改必需项", 409
            )
        return previous
    return {
        "target": target,
        "input_revision": task.applied_input_revision,
        "operation_id": str(operation.id),
        "values": values,
    }


def settle_delivery_step(session, conversation, task, run, status):
    if not current_delivery(task):
        return
    steps = [
        {**step, "status": status} if step["title"] == DELIVERY_STEP else step
        for step in task.plan["steps"]
    ]
    if steps != task.plan["steps"]:
        task.plan = {**task.plan, "steps": steps}
        task.plan_revision += 1
        task.row_version += 1
        task.updated_at = utcnow()
        task_event(session, conversation, task, "plan.updated", run=run, steps=steps)


def _requirements(run, task, record):
    return required_skills(
        run, task.selected_skills, record["values"]["required_skills"] if record else []
    )


def _episode(session, workspace_id, identifier):
    return EpisodeDAO(session).for_workspace(
        int(workspace_id), int(identifier), with_text=True, for_update=True
    )


def guard_standard_write(session, task, run, operation, values, identity, state):
    record = current_delivery(task)
    source_hash = None
    if record and "repair" in record:
        _guard_repair(operation, values, record["repair"])
    if operation.tool_name == STANDARD_TOOL:
        content_actions = {"create_asset", "create_shot", "set_shot_assets"}
        shot_text_touched = any(
            item.action == "create_shot"
            or item.action == "update_shot"
            and {"script", "source_excerpt"} & item.patch.model_fields_set
            for item in values.actions
        )
        touches_content = any(
            item.action in content_actions
            or item.action == "save_generation_settings"
            and "input_text" in item.values.model_fields_set
            or item.action in {"create_episode", "update_episode", "update_shot"}
            and {"script", "source_excerpt"}
            & getattr(item, "patch", getattr(item, "values", None)).model_fields_set
            for item in values.actions
        )
        if touches_content and record is None:
            raise WorkflowError(
                "standard_delivery_required", "请先用 update_plan 的 delivery 锁定本轮交付清单", 409
            )
        episode = (
            record["values"]["episode_id"] or record["target"].get("episode_id") if record else None
        )
        if episode and (
            values.episode_id is not None
            and str(values.episode_id) != episode
            or any(
                item.action == "update_episode"
                and "script" in item.patch.model_fields_set
                and str(item.episode_id) != episode
                for item in values.actions
            )
        ):
            raise WorkflowError(
                "business_subject_scope", "此批正文或分镜不属于交付清单中的分集", 403
            )
        shots = record["values"]["shots"] if record else None
        if shots and shots["from_episode_script"] and shot_text_touched:
            episode_id = str(values.episode_id)
            if (
                not identity.scope.standard_workspace_scope
                and episode_id not in identity.scope.allowed_subjects["episode"]
            ):
                raise WorkflowError(
                    "business_subject_scope", "本轮无权使用该分集正文作为分镜来源", 403
                )
            source_hash = _guard_source(session, operation, identity, episode_id, record)
        if record and "repair" not in record:
            keys = frozenset(
                workbench_key("generation_settings", item["object_id"], item["purpose"])
                for item in record["values"]["replace_prompts"]
            )
            identity = replace(identity, scope=replace(identity.scope, prompt_replacements=keys))
    required, issues = _requirements(run, task, record)
    activations = state.get("skill_activations", [])
    observed = {
        item["skill"]["id"]: item["skill"]
        for item in activations
        if item.get("active") and item.get("scope_id") == str(operation.scope_id)
    }
    if not (observed or required or issues):
        return identity, {}, source_hash
    call = session.get(AgentToolCall, operation.tool_call_id)
    turn = session.get(AgentTurn, call.turn_id)
    proofs = skill_delivery(turn, run, operation.scope_id, observed | required, activations)
    issues.extend(
        f"未在本步请求送达必用 Skill：{required[key]['name']}"
        for key in required.keys() - proofs.keys()
    )
    if issues:
        raise WorkflowError("standard_skill_required", "；".join(issues), 409)
    return identity, proofs, source_hash


def _guard_source(session, operation, identity, episode_id, record):
    target = record["target"]
    with _invocation_context(session, identity):
        require_workspace(
            session, int(target["project_id"]), int(target["workspace_id"]), writable=True
        )
        row = _episode(session, target["workspace_id"], episode_id)
    if row is None or not row.script.strip():
        raise WorkflowError("standard_source_required", "请先保存并读取分镜所依据的本集正文", 409)
    digest = sha256(row.script.encode()).hexdigest()
    if record.get("source_hash", digest) != digest:
        raise WorkflowError("standard_source_changed", "分镜来源正文已变更，请先确认新版本", 409)
    read = session.scalar(
        select(AgentOperation.id)
        .join(AgentToolCall, AgentToolCall.id == AgentOperation.tool_call_id)
        .where(
            AgentToolCall.turn_id < session.get(AgentToolCall, operation.tool_call_id).turn_id,
            AgentOperation.run_id == operation.run_id,
            AgentOperation.scope_id == operation.scope_id,
            AgentOperation.input_revision == operation.input_revision,
            AgentOperation.id < operation.id,
            AgentOperation.tool_name == "workbench__read_standard_workspace",
            AgentOperation.status == "succeeded",
            AgentOperation.result["workspace_id"].as_string() == target["workspace_id"],
            AgentOperation.result["episode"]["id"].as_string() == episode_id,
            AgentOperation.result["episode"]["row_version"].as_string() == str(row.row_version),
            AgentOperation.result["episode"]["script"].as_string() != "",
        )
        .limit(1)
    )
    if read is None:
        raise WorkflowError(
            "standard_source_required", "请先读取当前版本的本集剧本，再保存分镜", 409
        )
    return digest if "source_hash" not in record else None


def _guard_repair(operation, values, repair):
    def reject():
        raise WorkflowError(
            "standard_delivery_repair_only", "补缺只允许填本轮缺项，不改其它内容或提交媒体", 409
        )

    if operation.tool_name != STANDARD_TOOL:
        reject()
    for action in values.actions:
        match action.action:
            case "save_generation_settings":
                if action.preset_id is not None or action.reference_asset_ids:
                    reject()
                key = workbench_key("generation_settings", action.object, action.purpose)
                patch = action.values
            case "update_episode":
                key = workbench_key("episode", action.episode_id)
                patch = action.patch
            case "update_shot":
                key = workbench_key("shot", action.shot)
                patch = action.patch
            case "set_shot_assets":
                key = workbench_key("shot", action.shot)
                grant = repair.get(key, {})
                if grant.get("row_version") != str(action.row_version) or set(
                    map(str, action.asset_ids)
                ) != set(grant.get("asset_ids", [])):
                    reject()
                continue
            case _:
                reject()
        grant = repair.get(key)
        fields = patch.model_dump(mode="json", exclude_unset=True)
        version = fields.pop("row_version", None)
        if (
            not grant
            or version != grant["row_version"]
            or not fields
            or any(
                grant.get(field) is not True or not value or not value.strip()
                for field, value in fields.items()
            )
        ):
            reject()


def _delivery_changes(session, task, run, record, operation, pending=()):
    receipts = [
        row.changes
        for row in visible_business_outputs_locked(session, run, operation.scope_id)
        if row.id >= operation.id
        and row.input_revision == task.applied_input_revision
        and row.tool_name == STANDARD_TOOL
        and (row.result or {}).get("workspace_id") == record["target"]["workspace_id"]
    ]
    changes = defaultdict(dict)
    for item in chain(*receipts, pending):
        before = item["before"] or {}
        changes[workbench_resource_key(item)].update(
            {
                field: value
                for field, value in (item["after"] or {}).items()
                if value != before.get(field)
            }
        )
    return changes


def verify_replacement_locked(session, conversation, task, run, values, pending):
    record = current_delivery(task)
    if record is None:
        return
    spec = record["values"]
    if not (
        spec["shots"]
        and any(item.action == "delete_shot" for item in values.actions)
        or (spec["asset_names"] or spec["asset_ids"] or spec["shots"])
        and any(item.action == "delete_asset" for item in values.actions)
    ):
        return
    operation = session.get(AgentOperation, int(record["operation_id"]))
    identity = assistant_invocation_locked(session, conversation, task, run, operation)
    changes = _delivery_changes(session, task, run, record, operation, pending)
    issues = []
    # Check the proposed native state in this transaction, not after the old rows are archived.
    session.flush()
    with _invocation_context(session, identity):
        _check_native(
            session,
            values.project_id,
            values.workspace_id,
            identity.actor.user_id,
            record,
            identity.scope.allowed_subjects,
            identity.scope.standard_workspace_scope,
            changes,
            issues,
            {},
        )
    if issues:
        raise WorkflowError(
            "standard_replacement_incomplete",
            "新内容还没备齐，本次替换未保存，原内容保留。",
            details={"issues": issues},
        )


def assess_delivery_locked(session, conversation, task, run, turn, activations):
    record = current_delivery(task)
    if record is None:
        failed = AgentTaskDAO(session).latest_operation_error(
            run.id,
            STANDARD_TOOL,
            task.applied_input_revision,
            ("standard_delivery_required", "standard_skill_required"),
        )
        return ([failed["message"]] if failed else []), {}

    operation = session.get(AgentOperation, int(record["operation_id"]))
    identity = assistant_invocation_locked(session, conversation, task, run, operation)
    allowed = identity.scope.allowed_subjects
    whole = identity.scope.standard_workspace_scope
    pid, wid = (int(record["target"][field]) for field in ("project_id", "workspace_id"))
    changes = _delivery_changes(session, task, run, record, operation)
    required, issues = _requirements(run, task, record)
    if issues:
        return issues, {}
    if not changes and required:
        proofs = skill_delivery(turn, run, operation.scope_id, required, activations)
        issues.extend(
            f"未送达必用 Skill：{required[key]['name']}" for key in required.keys() - proofs.keys()
        )

    repair = {}
    with _invocation_context(session, identity):
        require_workspace(session, pid, wid)
        recoverable = _check_native(
            session,
            pid,
            wid,
            identity.actor.user_id,
            record,
            allowed,
            whole,
            changes,
            issues,
            repair,
        )
    if not (issues and repair and recoverable and turn is not None):
        return issues, {}
    # A redispatched Worker can still see the last answer before repair was started.
    if "repair" in record and (
        record["repair_after_turn_id"] != str(turn.id) or record["repair"] != repair
    ):
        return issues, {}
    try:
        require_assistant_capability_locked(session, identity.actor.user_id, "workbench_write")
    except BusinessError:
        return issues, {}
    return issues, repair


def _check_native(session, pid, wid, owner, record, allowed, whole, changes, issues, repair):
    values = record["values"]
    draft_dao = UserCreationDraftDAO(session)

    def offer(key, version, field, expected=True):
        repair.setdefault(key, {"row_version": str(version) if version is not None else None})[
            field
        ] = expected

    def check(key, label, field, value, mode, version, *, not_copy=""):
        if not mode:
            return
        saved = changes.get(key, {})
        if not value.strip():
            issues.append(f"{label}为空")
            offer(key, version, field)
        elif mode == "written" and saved.get(field) != value:
            issues.append(f"{label}没有本轮写入回执")
        elif not_copy.strip() and _plain(value) == _plain(not_copy) and saved.get(field) == value:
            issues.append(f"{label}照抄了原正文")

    def prompt(identifier, label, purpose, mode, *, not_copy=""):
        if mode is None:
            return
        draft = draft_dao.scoped(owner, wid, identifier, purpose, for_update=True)
        key = workbench_key("generation_settings", identifier, purpose)
        check(
            key,
            label,
            "input_text",
            draft.input_text if draft else "",
            mode,
            draft.row_version if draft else None,
            not_copy=not_copy,
        )

    asset_dao = AssetLibraryDAO(session)
    asset_names = defaultdict(list)
    assets = {}
    if (
        values["asset_names"]
        or values["asset_ids"]
        or values["shots"]
        and (values["shots"]["from_episode_script"] or values["shots"]["assets_by_position"])
    ):
        offset, total = 0, 1
        identifiers = None if whole else [int(value) for value in allowed["asset"]]
        while offset < total:
            rows, total = asset_dao.links(
                pid, wid, identifiers=identifiers, offset=offset, limit=100
            )
            for row, _, _ in rows:
                assets[row.id] = row
                asset_names[_plain(row.name)].append(row.id)
            offset += len(rows)
            if not rows:
                break
    asset_ids = {int(value) for value in values["asset_ids"]}
    for name in values["asset_names"]:
        matches = asset_names.get(_plain(name), [])
        if len(matches) != 1:
            issues.append(f"素材「{name}」缺失或名称不唯一")
        else:
            asset_ids.add(matches[0])
    for identifier in sorted(asset_ids):
        asset = assets.get(identifier)
        settings_key = workbench_key("generation_settings", identifier, "asset_image").partition(
            ":"
        )[2]
        if not asset and settings_key in allowed["generation_settings"]:
            asset = asset_dao.link(pid, wid, identifier)
        if not asset:
            issues.append(f"素材 {identifier} 不存在或不在本轮范围")
        else:
            prompt(
                identifier,
                f"素材「{asset.name}」图片提示词",
                "asset_image",
                values["asset_image_prompt"],
            )

    spec = values["shots"]
    if not (values["episode_script"] or spec):
        return whole or all(
            str(identifier) in allowed["asset"]
            or f"{identifier}:asset_image" in allowed["generation_settings"]
            for identifier in asset_ids
        )
    episode_id = values["episode_id"] or record["target"].get("episode_id")
    if not episode_id:
        episodes = [
            key.partition(":")[2]
            for key in changes
            if key.startswith("episode:") and not changes[key].get("deleted")
        ]
        if len(episodes) == 1:
            episode_id = episodes[0]
    episode_allowed = bool(episode_id and (whole or episode_id in allowed["episode"]))
    shot_ids = [int(value) for value in spec["ids"]] if spec else []
    if not episode_id or not episode_allowed and not shot_ids:
        issues.append("没有可核对的目标分集或镜头")
        return whole and not episode_id
    row = _episode(session, wid, episode_id)
    if row is None:
        issues.append("目标分集不存在")
        return False
    if (
        record.get("source_hash")
        and sha256(row.script.encode()).hexdigest() != record["source_hash"]
    ):
        issues.append("分镜来源正文已变更，请先确认新版本")
        return False
    if episode_allowed:
        check(
            workbench_key("episode", row.id),
            "本集剧本",
            "script",
            row.script,
            values["episode_script"],
            row.row_version,
        )
    elif values["episode_script"] or (spec and spec["from_episode_script"]):
        issues.append("本集剧本不在本轮范围")
    if not spec:
        return episode_allowed

    storyboard = ProjectStoryboardDAO(session)
    allowed_ids = {int(value) for value in allowed["shot"]}
    if (
        spec["script"] is None
        and not spec["from_episode_script"]
        and not spec["assets_by_position"]
    ):
        for purpose, mode in (
            ("storyboard_image", spec["image_prompt"]),
            ("storyboard_video", spec["video_prompt"]),
        ):
            if mode:
                allowed_ids.update(
                    int(key.partition(":")[0])
                    for key in allowed["generation_settings"]
                    if key.endswith(f":{purpose}")
                )
    ids = (
        None
        if episode_allowed and not shot_ids
        else [i for i in shot_ids if episode_allowed or i in allowed_ids]
    )
    shots, total = storyboard.list_rows(row.id, 0, 101, identifiers=ids)
    if shot_ids and total != len(set(shot_ids)) or not total:
        issues.append("有指定分镜未保存、已删除或不在本轮范围")
    if spec["count"] is not None and total != spec["count"]:
        issues.append(f"分镜数量为 {total}，要求 {spec['count']}")
    if (
        spec["duration_ms"] is not None
        and sum(shot.duration_ms for shot in shots) != spec["duration_ms"]
    ):
        issues.append(f"分镜总时长未达到约定的 {spec['duration_ms'] / 1000:g} 秒")
    if total > 100:
        issues.append("交付范围超过 100 镜，请按镜头范围核对")
        return False
    source_position = 0
    for shot in shots:
        key = workbench_key("shot", shot.id)
        label = f"第 {shot.position} 镜"
        check(key, f"{label}脚本", "script", shot.script, spec["script"], shot.row_version)
        if episode_allowed and spec["from_episode_script"]:
            position = (
                row.script.find(shot.source_excerpt, source_position)
                if shot.source_excerpt.strip()
                else -1
            )
            if position < 0:
                issues.append(f"{label}缺少可定位的连续原文")
                if row.script.strip() and not shot.source_excerpt.strip():
                    offer(key, shot.row_version, "source_excerpt")
            else:
                source_position = position
        wanted = set(map(int, spec["assets_by_position"].get(str(shot.position), [])))
        if spec["from_episode_script"]:
            wanted |= _named_assets(shot.source_excerpt, shot.script, asset_names)
        existing = set(storyboard.asset_ids(shot.id)) if wanted else set()
        missing = wanted - existing
        if (
            missing
            and (episode_allowed or str(shot.id) in allowed["shot"])
            and (whole or all(str(item) in allowed["asset"] for item in existing | missing))
            and missing <= assets.keys()
        ):
            offer(key, shot.row_version, "asset_ids", sorted(map(str, existing | missing)))
        for identifier in sorted(missing):
            issues.append(
                f"{label}未关联素材「{assets[identifier].name}」"
                if identifier in assets
                else f"{label}指定素材不在本轮范围"
            )
        for purpose, mode, name in (
            ("storyboard_image", spec["image_prompt"], "图片"),
            ("storyboard_video", spec["video_prompt"], "视频"),
        ):
            if (
                episode_allowed
                or str(shot.id) in allowed["shot"]
                or f"{shot.id}:{purpose}" in allowed["generation_settings"]
            ):
                prompt(
                    shot.id,
                    f"{label}{name}提示词",
                    purpose,
                    mode,
                    not_copy=shot.script
                    if episode_allowed or str(shot.id) in allowed["shot"]
                    else "",
                )
            elif mode:
                issues.append(f"{label}{name}设置不在本轮范围")
    return episode_allowed or set(shot_ids) <= allowed_ids


def _plain(text):
    return " ".join(text.casefold().split())


def _named_assets(excerpt, script, names):
    text = _plain(f"{excerpt}\n{script}")
    hits = {
        name
        for name in names
        if len(name) > 1
        and (
            re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) if name.isascii() else name in text
        )
    }
    return {
        names[name][0]
        for name in hits
        if len(names[name]) == 1 and not any(name != other and name in other for other in hits)
    }
