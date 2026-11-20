from short_drama.agent.tools.media_generation.get_generation_policy_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.tasks.policy import ReadGenerationPolicy
from short_drama.service.assistant.tasks.policy import generation_policy_locked


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return generation_policy_locked(
        session, conversation.owner_user_id, execution_target=task.execution_target
    ).model_dump(mode="json")


SPEC = runtime_spec(
    "runtime__get_generation_policy",
    DESCRIPTION,
    ReadGenerationPolicy,
    invoke_locked,
    effect="read",
    hidden=True,
)
