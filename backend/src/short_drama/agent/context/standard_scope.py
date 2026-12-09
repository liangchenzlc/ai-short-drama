"""Existing frozen scope and source rules, kept with their actual responsibility."""

from sqlalchemy.orm import Session

from short_drama.agent.tools.contracts import STANDARD_WRITE_TOOLS
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.assistant.tasks.task import AgentTaskDAO
from short_drama.domain.assistant.tasks.task import AgentTask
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


def standard_result_keys(session: Session, owner: int, task: AgentTask) -> set[str]:
    from short_drama.agent.context.standard_results import native_result_locked
    from short_drama.service.creation.workspaces.access import require_workspace

    result = set()
    for operation in AgentTaskDAO(session).successful_operations(task.id, STANDARD_WRITE_TOOLS):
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
