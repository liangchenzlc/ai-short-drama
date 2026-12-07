from short_drama.agent.tools.contracts import STANDARD_ASSETS_TOOL, ToolSpec
from short_drama.agent.tools.standard.edit_assets_description import DESCRIPTION
from short_drama.schemas.assistant.operations.standard_assets import EditStandardAssets
from short_drama.service.assistant.operations.standard import apply_standard_patch_locked

SPEC = ToolSpec(
    name=STANDARD_ASSETS_TOOL,
    description=DESCRIPTION,
    args_schema=EditStandardAssets,
    handler=apply_standard_patch_locked,
    effect="write",
    required_capability="workbench_write",
    modes=frozenset({"standard"}),
    write_domain="standard",
)
