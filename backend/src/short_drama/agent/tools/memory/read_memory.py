from short_drama.agent.memory.reads import read_memory_locked
from short_drama.agent.tools.memory.read_memory_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import ReadMemory


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return read_memory_locked(session, conversation, task, operation, values)


SPEC = runtime_spec(
    "runtime__read_memory",
    DESCRIPTION,
    ReadMemory,
    invoke_locked,
    effect="read",
    required_capability="memory_read",
    default_modes="always",
    child_allowed=False,
    hidden=True,
)
