from short_drama.agent.context.working_set import RecordObservation, record_locked
from short_drama.agent.tools.context.record_task_observation_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return record_locked(session, conversation, task, operation, values, settings)


SPEC = runtime_spec(
    "runtime__record_task_observation",
    DESCRIPTION,
    RecordObservation,
    invoke_locked,
    effect="context",
)
