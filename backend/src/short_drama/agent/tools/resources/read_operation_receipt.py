from short_drama.agent.context.operation_receipts import read_receipt_locked
from short_drama.agent.tools.resources.read_operation_receipt_description import DESCRIPTION
from short_drama.agent.tools.results import read_results_locked
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import ReadReceipt


def invoke_locked(
    session,
    conversation,
    task,
    operation,
    values,
    settings,
    *,
    state=None,
    tool_lookup=None,
    resource_prepared=None,
):
    if values.view == "saved_entities":
        return read_results_locked(session, conversation, task, operation, values, settings)
    return read_receipt_locked(
        session, conversation, task, operation, values, tool_lookup=tool_lookup, state=state
    )


SPEC = runtime_spec(
    "runtime__read_operation_receipt",
    DESCRIPTION,
    ReadReceipt,
    invoke_locked,
    skill_state=True,
    effect="read",
    hidden=True,
)
