from short_drama.agent.tools.contracts import STANDARD_WRITING_TOOL, ToolSpec
from short_drama.agent.tools.standard.edit_writing_description import DESCRIPTION
from short_drama.schemas.assistant.operations.standard_writing import EditStandardWriting
from short_drama.service.assistant.operations.standard import apply_standard_patch_locked

SPEC = ToolSpec(
    name=STANDARD_WRITING_TOOL,
    description=DESCRIPTION,
    args_schema=EditStandardWriting,
    handler=apply_standard_patch_locked,
    effect="write",
    required_capability="workbench_write",
    modes=frozenset({"standard"}),
    default_modes=frozenset({"standard"}),
    write_domain="standard",
)
