from short_drama.agent.skill.contracts import ReadSkillResource
from short_drama.agent.skill.resource_reads import (
    prepare_skill_resource,
    read_skill_resource_locked,
)
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.agent.tools.skill.read_skill_resource_description import DESCRIPTION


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
    return read_skill_resource_locked(
        session,
        conversation,
        task,
        operation,
        values,
        settings,
        state=state,
        tool_lookup=tool_lookup,
        resource_prepared=resource_prepared,
    )


SPEC = runtime_spec(
    "runtime__read_skill_resource",
    DESCRIPTION,
    ReadSkillResource,
    invoke_locked,
    prepare=prepare_skill_resource,
    skill_state=True,
    effect="read",
    default_modes="always",
)
