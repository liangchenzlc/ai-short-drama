"""Direct tool mutations on account-scoped memory items."""

from sqlalchemy import select

from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.assistant.memory.memory import AgentMemoryDAO
from short_drama.domain.assistant.memory.memory import AgentMemoryItem
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.schemas.assistant.memory.memory import MemoryCreate
from short_drama.service.assistant.memory.memory_store import (
    apply_memory_command_locked,
    checked_scope,
    create_memory_locked,
    require_memory_enabled,
)


def execute_memory_locked(session, conversation, task, operation, values, settings):
    require_memory_enabled(session, conversation.owner_user_id)
    scope = checked_scope(session, conversation.owner_user_id)
    previous = session.scalar(
        select(AgentOperation)
        .where(
            AgentOperation.task_id == task.id,
            AgentOperation.tool_name == operation.tool_name,
            AgentOperation.payload_hash == operation.payload_hash,
            AgentOperation.status == "succeeded",
        )
        .limit(1)
    )
    if previous:
        operation.result_refs = previous.result_refs
        return {**previous.result, "already_applied": True, "operation_id": str(previous.id)}
    action = values.action
    before = None
    if action == "remember":
        create = MemoryCreate(
            kind=values.kind,
            memory_key=values.memory_key,
            title=values.title,
            content=values.content,
        )
        row = create_memory_locked(session, conversation.owner_user_id, create)
    else:
        row = session.scalar(
            AgentMemoryDAO(session)
            .rows(scope, active=False)
            .where(AgentMemoryItem.id == values.memory_id)
            .with_for_update()
        )
        if row is None:
            raise NotFound("记忆不存在或超出当前任务范围")
        if row.content_version != values.content_version:
            raise Conflict("记忆版本已变化，请读取当前版本")
        if action == "update" and not values.content:
            raise WorkflowError("invalid_tool_arguments", "更新记忆需要正文", 422)
        before = {
            "id": str(row.id),
            "content_version": str(row.content_version),
            "state": row.state,
        }
        apply_memory_command_locked(
            session, row, action, values.content if action == "update" else None
        )
    session.flush()
    reference = {
        "kind": "memory",
        "id": str(row.id),
        "name": row.title,
        "content_version": str(row.content_version),
        "state": row.state,
    }
    operation.result_refs = [reference]
    operation.changes = [
        {
            "kind": "memory",
            "id": str(row.id),
            "before": before,
            "after": reference,
        }
    ]
    return {"memory": reference, "already_applied": False}
