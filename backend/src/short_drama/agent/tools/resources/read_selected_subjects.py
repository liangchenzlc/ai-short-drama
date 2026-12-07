from short_drama.agent.runtime.read_tools import _read_selected
from short_drama.agent.tools.resources.read_selected_subjects_description import DESCRIPTION
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.operations.tool_inputs import ReadSelectedSubjects


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    return _read_selected(session, conversation, task, values)


SPEC = runtime_spec(
    "runtime__read_selected_subjects",
    DESCRIPTION,
    ReadSelectedSubjects,
    invoke_locked,
    effect="read",
    default_modes=frozenset({"standard", "infinite_canvas"}),
)
