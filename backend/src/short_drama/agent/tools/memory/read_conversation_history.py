from short_drama.agent.memory.reads import read_history_locked
from short_drama.agent.tools.memory.read_conversation_history_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import ReadHistory


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return read_history_locked(session, conversation, task, operation, values)


SPEC = runtime_spec(
    "runtime__read_conversation_history",
    DESCRIPTION,
    ReadHistory,
    invoke_locked,
    effect="read",
    child_allowed=False,
    hidden=True,
)
