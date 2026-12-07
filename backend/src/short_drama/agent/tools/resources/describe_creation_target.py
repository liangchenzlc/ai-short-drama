from short_drama.agent.runtime.read_tools import _describe
from short_drama.agent.tools.resources.describe_creation_target_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import DescribeTarget


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return _describe(session, conversation, task, operation, values)


SPEC = runtime_spec(
    "runtime__describe_creation_target",
    DESCRIPTION,
    DescribeTarget,
    invoke_locked,
    effect="read",
    default_modes=frozenset({"infinite_canvas"}),
)
