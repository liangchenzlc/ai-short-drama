from short_drama.agent.memory.commands import execute_memory_locked
from short_drama.agent.tools.memory.manage_memory_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import ManageMemory


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return execute_memory_locked(session, conversation, task, operation, values, settings)


SPEC = runtime_spec(
    "runtime__manage_memory",
    DESCRIPTION,
    ManageMemory,
    invoke_locked,
    effect="write",
    required_capability="memory_write",
    default_modes="always",
    child_allowed=False,
    hidden=True,
)
