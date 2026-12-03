"""Keep the native patch executor; narrow each creative batch to the bound turn."""

from dataclasses import replace

from sqlalchemy import select

from short_drama.agent.tools.contracts import STANDARD_TOOL
from short_drama.core.exceptions import WorkflowError
from short_drama.domain import (
    Episode,
    EpisodeScriptRevision,
    StoryDocument,
    Subject,
    WorkspaceSettings,
)
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.service.assistant.operations.workspace import read_current_episode
from short_drama.service.creation.workspaces.access import require_workspace

_STORY = {"synopsis", "global_outline"}


def _deny(message="本轮未授权修改此内容。"):
    raise WorkflowError("creative_scope", message, 403)


def _conflict():
    raise WorkflowError("creative_version_conflict", "内容已变化，请重新核对后发送。", 409)


def _fields(model, *excluded):
    return model.model_dump(exclude_unset=True, exclude=set(excluded))


def saved_changes(session, task, revision, *, exclude=0):
    return (
        change
        for operation in session.scalars(
            select(AgentOperation)
            .where(
                AgentOperation.task_id == task.id,
                AgentOperation.input_revision == revision,
                AgentOperation.tool_name == STANDARD_TOOL,
                AgentOperation.business_invocation_id.is_not(None),
                AgentOperation.id != exclude,
            )
            .order_by(AgentOperation.id)
        )
        for change in operation.changes
    )


def guard_creative_patch(session, task, operation, values, identity):
    route = task.effective_state.get("creative_route") or {}
    if operation.tool_name != STANDARD_TOOL or route.get("action") != "write":
        _deny()
    target = identity.scope.execution_target
    if (
        str(values.project_id) != target["project_id"]
        or str(values.workspace_id) != target["workspace_id"]
    ):
        _deny()
    workspace = require_workspace(session, values.project_id, values.workspace_id, writable=True)
    known = session.scalars(
        select(Episode)
        .where(Episode.workspace_id == workspace.id, Episode.deleted_at.is_(None))
        .order_by(Episode.position)
        .with_for_update()
    ).all()
    episodes = {row.id: row for row in known}
    latest, completed, created = {}, set(), set()
    occupied = {row.id: row.position for row in known}
    for change in saved_changes(session, task, operation.input_revision, exclude=operation.id):
        kind, identifier = change["kind"], int(change["id"])
        latest[kind, identifier] = change["after"]["row_version"]
        if kind == "episode" and change["before"] is None:
            created.add(identifier)
        for field, value in change["after"].items():
            if value:
                completed.add(_key(field, kind, identifier, occupied))
    split = route.get("split")
    allowed, script_rewrites = set(), set()
    settings = session.get(WorkspaceSettings, workspace.id, with_for_update=True)
    count = len(occupied)
    if split and workspace.episodes_version != int(split["version"]) + len(created):
        _conflict()
    planned = settings.planned_episode_count or 1

    def grant_fields(kind, row, patch, *, creating=False, planned_position=None):
        if getattr(patch, "change_source", None) not in (None, "edit"):
            _deny()
        changes = _fields(patch, "row_version", "change_source")
        if creating:
            changes.pop("title", None)
            if changes.get("script") == "":
                changes.pop("script")
        if "title" in changes or not changes and not creating:
            _deny("本轮只允许保存点名的文字字段。")
        for field, text in changes.items():
            if not isinstance(text, str) or not text.strip():
                _deny("不能清空未明确要求删除的文字。")
            identifier = (
                row.workspace_id if kind == "story" else row.id if row is not None else None
            )
            key = _key(field, kind, identifier, occupied, position=planned_position)
            grant = route["grants"].get(key)
            if grant is None or key in completed:
                _deny()
            if field in {"outline", "script"} and split:
                unmet_story = (_STORY & route["grants"].keys()) - completed
                unmet_outline = (
                    item
                    for item in route["grants"]
                    if item.startswith("outline:") and item not in completed
                )
                if unmet_story or field == "script" and any(unmet_outline):
                    _deny("请先保存梗概与全部分集大纲，再继续此步骤。")
                if (
                    field == "script"
                    and row is not None
                    and not read_current_episode(session, operation, row, "outline")
                ):
                    _deny("请先读取这集已保存的大纲，再起草正文。")
            if row is not None:
                if kind == "episode" and (
                    grant.get("entity_id") != str(identifier)
                    and not (grant.get("entity_id") is None and identifier in created)
                ):
                    _conflict()
                expected = latest.get((kind, identifier), grant["version"])
                if str(row.row_version) != expected or str(patch.row_version) != str(
                    row.row_version
                ):
                    _conflict()
                current = getattr(row, field)
                if grant["mode"] == "fill" and current.strip():
                    _conflict()
                if field == "script" and grant["mode"] == "rewrite" and current.strip():
                    if len(values.actions) != 1 or len(changes) != 1:
                        _deny("整集正文重写请独立提交，以便只撤销本集正文。")
                    script_rewrites.add(identifier)
                if span := grant.get("span"):
                    if current[span["start"] : span["end"]] != span["text"]:
                        _conflict()
                    text = current[: span["start"]] + text + current[span["end"] :]
                    setattr(patch, field, text)
                allowed.add((kind, str(identifier)))
            if creating and field != "outline":
                _deny("新建分集时先保存大纲，不同时起草正文。")
            completed.add(key)

    for action in values.actions:
        match action.action:
            case "update_story_document":
                row = session.get(StoryDocument, workspace.id, with_for_update=True)
                grant_fields("story", row, action.patch)
            case "update_subject":
                row = (
                    session.get(Subject, action.subject, with_for_update=True)
                    if isinstance(action.subject, int)
                    else None
                )
                if row is None or row.workspace_id != workspace.id or row.archived_at:
                    _deny()
                grant_fields("subject", row, action.patch)
            case "update_episode":
                row = episodes.get(action.episode_id)
                if row is None:
                    _deny()
                grant_fields("episode", row, action.patch)
            case "save_workspace_settings":
                if not split or planned == split["count"]:
                    _deny()
                desired = split["count"]
                if (
                    _fields(action.values, "row_version")
                    != {
                        "format": "single" if desired == 1 else "series",
                        "planned_episode_count": desired,
                    }
                    or settings.row_version != action.values.row_version
                    or str(settings.row_version) != split["settings_version"]
                ):
                    _deny("只能保存本轮已确认的分集规格。")
                planned = desired
            case "create_episode":
                if not split or planned != split["count"] or count >= planned:
                    _deny("只能在确认的集数内补齐新分集。")
                if not action.values.outline.strip():
                    _deny("请给新增分集一并填写大纲。")
                count += 1
                grant_fields("episode", None, action.values, creating=True, planned_position=count)
            case _:
                _deny()
    allowed_subjects = dict(identity.scope.allowed_subjects)
    for kind, identifier in allowed:
        allowed_subjects[kind] = allowed_subjects.get(kind, frozenset()) | {identifier}
    return replace(
        identity,
        scope=replace(
            identity.scope,
            allowed_subjects=allowed_subjects,
            standard_workspace_scope=bool(split),
            script_rewrites=frozenset(script_rewrites),
        ),
    )


def _key(field, kind, identifier, occupied, *, position=None):
    if kind == "episode":
        return f"{field}:{position or occupied.get(identifier)}"
    if kind == "subject":
        return f"{field}:{identifier}"
    return field


def incomplete_creative_delivery(session, task):
    route = task.effective_state["creative_route"]
    if route["action"] in {"director", "subjects"}:
        from short_drama.agent.task.director import DIRECTOR_PROPOSAL_TOOL
        from short_drama.agent.tools.context.propose_subjects import NAME as SUBJECT_PROPOSAL_TOOL

        tool, missing = (
            (DIRECTOR_PROPOSAL_TOOL, "拍摄计划未保存")
            if route["action"] == "director"
            else (SUBJECT_PROPOSAL_TOOL, "主体候选未提交")
        )

        saved = session.scalar(
            select(AgentOperation.id)
            .where(
                AgentOperation.task_id == task.id,
                AgentOperation.input_revision == task.applied_input_revision,
                AgentOperation.tool_name == tool,
                AgentOperation.status == "succeeded",
            )
            .limit(1)
        )
        return [] if saved else [missing]
    if route["action"] != "write":
        return []
    workspace = int(task.execution_target["workspace_id"])
    occupied = dict(
        session.execute(
            select(Episode.id, Episode.position).where(
                Episode.workspace_id == workspace,
                Episode.deleted_at.is_(None),
            )
        ).all()
    )
    completed = {
        _key(field, change["kind"], int(change["id"]), occupied)
        for change in saved_changes(session, task, task.applied_input_revision)
        for field, value in change["after"].items()
        if value
    }
    labels = {
        "synopsis": "故事梗概",
        "global_outline": "全局大纲",
        "description": "主体描述",
        "outline": "大纲",
        "script": "正文",
    }
    issues = []
    for key in route["grants"].keys() - completed:
        field, _, position = key.partition(":")
        prefix = f"第 {position} 集" if field in {"outline", "script"} else ""
        issues.append(f"{prefix}{labels[field]}未保存")
    if split := route.get("split"):
        settings = session.get(WorkspaceSettings, workspace)
        if settings.planned_episode_count != split["count"] or len(occupied) != split["count"]:
            issues.append(f"未保存 {split['count']} 集的分集规格与目录")
    return issues


def write_receipt(session, task, changes, references):
    route = task.effective_state.get("creative_route") or {}
    grants = route.get("grants", {})
    items = {}
    for change in changes:
        before, after = change["before"], change["after"]
        if not before:
            continue
        fields = [
            field
            for field in after
            if field in {"synopsis", "global_outline", "outline", "script", "description"}
        ]
        if not fields:
            continue
        episode = session.get(Episode, int(change["id"])) if change["kind"] == "episode" else None
        archived = (
            episode is not None
            and "script" in fields
            and bool((before.get("script") or "").strip())
            and grants.get(f"script:{episode.position}", {}).get("mode") == "rewrite"
        )
        item = {"fields": fields, **({"episode": episode.position} if episode else {})}
        if archived:
            saved = session.scalar(
                select(EpisodeScriptRevision.id).where(
                    EpisodeScriptRevision.episode_id == episode.id,
                    EpisodeScriptRevision.after_version == int(after["row_version"]),
                )
            )
            if saved is None:
                _conflict()
            item["archive_id"] = str(saved)
        items[change["kind"], change["id"]] = item
    return [
        {**ref, "creative_change": items[ref["kind"], ref["id"]]}
        if (ref["kind"], ref["id"]) in items
        else ref
        for ref in references
    ]
