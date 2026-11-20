from short_drama.agent.skill.progressive import release_locked
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.agent.tools.skill.release_skill_description import DESCRIPTION
from short_drama.schemas.assistant.operations.tool_inputs import ReleaseSkill


def invoke_locked(
    session,
    conversation,
    task,
    operation,
    values,
    settings,
    *,
    state,
    tool_lookup,
    resource_prepared=None,
):
    return release_locked(session, conversation, task, operation, values, settings, state=state)


SPEC = runtime_spec(
    "runtime__release_skill",
    DESCRIPTION,
    ReleaseSkill,
    invoke_locked,
    skill_state=True,
    effect="context",
    fixed=True,
)
