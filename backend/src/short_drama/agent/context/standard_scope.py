"""Existing frozen scope and source rules, kept with their actual responsibility."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.agent.context.subjects import snapshot_subjects
from short_drama.agent.tools.contracts import STANDARD_TOOL as STANDARD_TOOL
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.assistant.tasks.task import AgentTaskDAO
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.schemas.creation.workspaces.changes import workbench_resource_key


def task_execution_target(target):
    from pydantic import ValidationError

    from short_drama.schemas.assistant.tasks.task import TaskExecutionTarget

    if target is None:
        return None
    try:
        return TaskExecutionTarget.model_validate(target)
    except ValidationError as error:
        raise WorkflowError(
            "assistant_target_incomplete", "旧任务目标不完整，请新建任务", 409
        ) from error


def _primary_operations(session: Session, task: AgentTask) -> list[AgentOperation]:
    return list(
        session.scalars(
            select(AgentOperation)
            .where(
                AgentOperation.task_id == task.id,
                AgentOperation.tool_name.in_(
                    ("set_image_group_primary", "submit_generation_batch")
                ),
                AgentOperation.status.in_(("succeeded", "failed", "conflict")),
            )
            .order_by(AgentOperation.id)
        ).all()
    )


def standard_result_keys(session: Session, owner: int, task: AgentTask) -> set[str]:
    from short_drama.agent.context.standard_results import native_result_locked
    from short_drama.service.creation.workspaces.access import require_workspace

    result = set()
    for operation in AgentTaskDAO(session).successful_operations(task.id, STANDARD_TOOL):
        stored = operation.result or {}
        project_id, workspace_id = stored.get("project_id"), stored.get("workspace_id")
        if not project_id or not workspace_id:
            continue
        created = {
            workbench_resource_key(change)
            for change in operation.changes
            if change["before"] is None
        }
        try:
            require_workspace(session, project_id, workspace_id)
        except NotFound:
            continue
        for reference in operation.result_refs:
            key = workbench_resource_key(reference)
            if key not in created:
                continue
            try:
                native = native_result_locked(session, project_id, workspace_id, reference)
            except NotFound:
                continue
            if native.get("row_version") is not None:
                result.add(f"{project_id}:{project_id}:{workspace_id}:{key}")
    return result


def _scope(task: AgentTask, request: dict, prior: list[AgentOperation]) -> tuple[dict, dict]:
    project_id = str(task.execution_target["project_id"])
    current = {
        (item["kind"], item["id"]): item
        for item in snapshot_subjects(task.context_snapshot)
        if item["source_kind"] == "project"
        and item["project_id"] == project_id
        and item["kind"] in {"asset", "shot"}
    }
    selected = {
        (item["kind"], item["id"])
        for item in snapshot_subjects(request["snapshot"])
        if (item["kind"], item["id"]) in current and item["project_id"] == project_id
    }
    created, versions, names = set(), {}, {}
    for key, item in current.items():
        versions[key], names[key] = int(item["revision"]), item["name"]
    for operation in prior:
        if (operation.result or {}).get("project_id") != project_id:
            continue
        for change in operation.changes:
            if change["kind"] not in {"asset", "shot"}:
                continue
            key = change["kind"], change["id"]
            if change["before"] is None:
                created.add(key)
            if key in current or key in created:
                versions[key] = max(versions.get(key, 0), int(change["after"]["row_version"]))
                if key not in names:
                    names[key] = change["after"].get("name", change["after"].get("title", ""))
    directive = request["directive"]
    allowed = selected | created
    if directive.action != "create":
        targets = {key for key in allowed if key[0] == directive.kind}
        if directive.selector == "selected":
            targets &= selected
        elif directive.selector == "results":
            targets &= created
        else:
            targets = {
                key
                for key in targets
                if key[1] == directive.selector.removeprefix("ID").strip()
                or names.get(key) == directive.selector
            }
            if len(targets) != 1:
                raise Conflict("指令对象不唯一或未选入，请明确素材／分镜的名称或 ID")
        if not targets:
            raise Conflict("没有与原指令匹配的已选主体或本任务成果")
        allowed = targets | (
            {key for key in allowed if key[0] == "asset"} if directive.associate else set()
        )
    return {
        kind: [key[1] for key in allowed if key[0] == kind] for kind in ("asset", "shot")
    }, versions
