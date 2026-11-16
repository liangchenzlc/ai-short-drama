from short_drama.agent.resources.tool_reads import read_resource_locked
from short_drama.agent.tools.resources.read_resource_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import ReadResource


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return read_resource_locked(session, conversation, task, operation, values, settings)


SPEC = runtime_spec(
    "runtime__read_resource",
    DESCRIPTION,
    ReadResource,
    invoke_locked,
    effect="read",
)
