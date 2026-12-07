from short_drama.agent.tools.contracts import STANDARD_GENERATION_TOOL, ToolSpec
from short_drama.agent.tools.standard.save_generation_settings_description import DESCRIPTION
from short_drama.schemas.assistant.operations.standard_generation import (
    SaveStandardGenerationSettings,
)
from short_drama.service.assistant.operations.standard import apply_standard_patch_locked

SPEC = ToolSpec(
    name=STANDARD_GENERATION_TOOL,
    description=DESCRIPTION,
    args_schema=SaveStandardGenerationSettings,
    handler=apply_standard_patch_locked,
    effect="write",
    required_capability="workbench_write",
    modes=frozenset({"standard"}),
    write_domain="standard",
)
