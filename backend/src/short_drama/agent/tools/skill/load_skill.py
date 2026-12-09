from short_drama.agent.skill.progressive import load_locked
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.agent.tools.skill.load_skill_description import DESCRIPTION
from short_drama.schemas.assistant.operations.tool_inputs import LoadSkill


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
    return load_locked(
        session,
        conversation,
        task,
        operation,
        values,
        settings,
        state=state,
        tool_lookup=tool_lookup,
    )


SPEC = runtime_spec(
    "runtime__load_skill",
    DESCRIPTION,
    LoadSkill,
    invoke_locked,
    skill_state=True,
    effect="context",
    default_modes="always",
)
