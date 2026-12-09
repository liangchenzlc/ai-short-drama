"""Read-only memory and conversation history tool handlers."""

from short_drama.agent.runtime.read_tools import _read_history
from short_drama.core.exceptions import WorkflowError
from short_drama.service.assistant.memory.memory_store import (
    checked_scope,
    read_memories_locked,
    require_memory_enabled,
    search_memory_locked,
)


def read_memory_locked(session, conversation, task, operation, values):
    require_memory_enabled(session, conversation.owner_user_id)
    scope = checked_scope(session, conversation.owner_user_id)
    if values.mode == "search":
        return search_memory_locked(session, scope, values.query, limit=min(values.limit, 20))
    if len(set(values.ids)) != len(values.ids):
        raise WorkflowError("invalid_tool_arguments", "记忆 ID 不能重复", 422)
    return read_memories_locked(
        session,
        scope,
        values.ids,
        versions=values.versions,
        offset=values.offset,
        character_limit=values.character_limit,
    )


def read_history_locked(session, conversation, task, operation, values):
    return _read_history(session, conversation, task, values, values.character_limit)
