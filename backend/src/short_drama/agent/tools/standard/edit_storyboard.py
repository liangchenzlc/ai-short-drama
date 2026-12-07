from short_drama.agent.tools.contracts import STANDARD_STORYBOARD_TOOL, ToolSpec
from short_drama.agent.tools.standard.edit_storyboard_description import DESCRIPTION
from short_drama.schemas.assistant.operations.standard_storyboard import EditStandardStoryboard
from short_drama.service.assistant.operations.standard import apply_standard_patch_locked

SPEC = ToolSpec(
    name=STANDARD_STORYBOARD_TOOL,
    description=DESCRIPTION,
    args_schema=EditStandardStoryboard,
    handler=apply_standard_patch_locked,
    effect="write",
    required_capability="workbench_write",
    modes=frozenset({"standard"}),
    write_domain="standard",
)
