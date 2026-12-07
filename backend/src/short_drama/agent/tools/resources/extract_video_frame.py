from short_drama.agent.tools.contracts import EXTRACT_VIDEO_FRAME_TOOL, ToolSpec
from short_drama.agent.tools.resources.extract_video_frame_description import DESCRIPTION
from short_drama.schemas.assistant.operations.video_frame import ExtractVideoFrame
from short_drama.service.assistant.operations.video_frame import (
    extract_video_frame_locked,
    prepare_extract_video_frame,
)

SPEC = ToolSpec(
    name=EXTRACT_VIDEO_FRAME_TOOL,
    description=DESCRIPTION,
    args_schema=ExtractVideoFrame,
    handler=extract_video_frame_locked,
    prepare=prepare_extract_video_frame,
    effect="write",
    required_capability="workbench_write",
    modes=frozenset({"standard", "infinite_canvas"}),
    write_domain="media",
)
