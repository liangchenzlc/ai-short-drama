from short_drama.agent.tools.resources.read_task_results_description import DESCRIPTION
from short_drama.agent.tools.results import read_results_locked
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import ReadTaskResults


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return read_results_locked(session, conversation, task, operation, values, settings)


SPEC = runtime_spec(
    "runtime__read_task_results",
    DESCRIPTION,
    ReadTaskResults,
    invoke_locked,
    effect="read",
)
