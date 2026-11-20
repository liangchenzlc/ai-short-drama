from short_drama.agent.skill.contracts import SearchSkills
from short_drama.agent.skill.loading import search_locked
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.agent.tools.skill.search_skills_description import DESCRIPTION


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
    return search_locked(session, conversation, task, operation, values, settings, state=state)


SPEC = runtime_spec(
    "runtime__search_skills",
    DESCRIPTION,
    SearchSkills,
    invoke_locked,
    skill_state=True,
    effect="read",
    fixed=True,
    hidden=True,
)
