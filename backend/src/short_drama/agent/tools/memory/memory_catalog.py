from short_drama.agent.tools.memory.memory_catalog_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import MemoryCatalog
from short_drama.service.assistant.memory.memory_store import (
    checked_scope,
    memory_catalog_locked,
    require_memory_enabled,
)


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    require_memory_enabled(session, conversation.owner_user_id)
    scope = checked_scope(session, conversation.owner_user_id)
    return memory_catalog_locked(session, scope, offset=values.offset, limit=values.limit)


SPEC = runtime_spec(
    "runtime__memory_catalog",
    DESCRIPTION,
    MemoryCatalog,
    invoke_locked,
    effect="read",
    required_capability="memory_read",
    child_allowed=False,
    hidden=True,
)
