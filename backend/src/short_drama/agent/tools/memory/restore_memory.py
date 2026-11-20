from short_drama.agent.memory.commands import execute_memory_locked
from short_drama.agent.tools.memory.restore_memory_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import RestoreMemory


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return execute_memory_locked(session, conversation, task, operation, values, settings)


SPEC = runtime_spec(
    "runtime__restore_memory",
    DESCRIPTION,
    RestoreMemory,
    invoke_locked,
    effect="write",
    required_capability="memory_write",
    child_allowed=False,
    hidden=True,
)
