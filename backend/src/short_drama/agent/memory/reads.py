from copy import deepcopy

from short_drama.agent.runtime.read_tools import _read_history
from short_drama.agent.tools.contracts import MEMORY_READ_LIMIT
from short_drama.core.exceptions import WorkflowError
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.service.assistant.memory.memory_store import (
    checked_scope,
    memory_catalog_locked,
    read_memories_locked,
    require_memory_enabled,
    search_memory_locked,
)


def _read(session, conversation, task, operation, values, *, history):
    run = session.get(AgentRun, operation.run_id)
    checkpoint = deepcopy(run.checkpoint)
    remaining = MEMORY_READ_LIMIT - checkpoint.get("memory_read_characters", 0)
    if remaining <= 0:
        raise WorkflowError(
            "agent_memory_read_budget_exhausted", "本次任务已达到历史资料读取上限", 409
        )
    budget = min(values.character_limit, remaining)
    if history:
        result = _read_history(session, conversation, task, values, budget)
    else:
        require_memory_enabled(session, conversation.owner_user_id)
        if len(set(values.ids)) != len(values.ids):
            raise WorkflowError("invalid_tool_arguments", "记忆 ID 不能重复", 422)
        scope = checked_scope(session, conversation.owner_user_id)
        result = read_memories_locked(
            session,
            scope,
            values.ids,
            versions=values.versions,
            offset=values.offset,
            character_limit=budget,
        )
    checkpoint["memory_read_characters"] = checkpoint.get("memory_read_characters", 0) + sum(
        len(item["content"]) for item in result["items"]
    )
    run.checkpoint = checkpoint
    return result


def read_memory_locked(session, conversation, task, operation, values):
    if values.mode == "catalog":
        require_memory_enabled(session, conversation.owner_user_id)
        scope = checked_scope(session, conversation.owner_user_id)
        return memory_catalog_locked(session, scope, offset=values.offset, limit=values.limit)
    if values.mode == "search":
        require_memory_enabled(session, conversation.owner_user_id)
        scope = checked_scope(session, conversation.owner_user_id)
        return search_memory_locked(session, scope, values.query, limit=min(values.limit, 20))
    return _read(session, conversation, task, operation, values, history=False)


def read_history_locked(session, conversation, task, operation, values):
    return _read(session, conversation, task, operation, values, history=True)
