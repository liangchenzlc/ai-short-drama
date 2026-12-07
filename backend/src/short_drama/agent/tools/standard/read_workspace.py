from short_drama.agent.tools.contracts import ToolSpec
from short_drama.agent.tools.standard.read_workspace_description import DESCRIPTION
from short_drama.schemas.assistant.operations.workspace import ReadStandardWorkspace
from short_drama.service.assistant.operations.workspace import read_standard_workspace_locked

SPEC = ToolSpec(
    name="workbench__read_standard_workspace",
    description=DESCRIPTION,
    args_schema=ReadStandardWorkspace,
    handler=read_standard_workspace_locked,
    modes=frozenset({"standard"}),
    default_modes=frozenset({"standard"}),
)
