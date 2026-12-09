from short_drama.agent.skill.contracts import SearchSkills
from short_drama.agent.skill.progressive import catalog_locked
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.agent.tools.skill.search_skills_description import DESCRIPTION
from short_drama.domain.assistant.execution.models import AgentRun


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
    return catalog_locked(
        session,
        conversation.owner_user_id,
        task,
        settings,
        state=state,
        run=session.get(AgentRun, operation.run_id),
        query=values.query,
        offset=values.offset,
        limit=values.limit,
        search=True,
    )


SPEC = runtime_spec(
    "runtime__search_skills",
    DESCRIPTION,
    SearchSkills,
    invoke_locked,
    skill_state=True,
    effect="read",
    hidden=True,
)
