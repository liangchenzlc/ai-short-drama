from short_drama.ai.adapters.audio.canvas_audio import (
    ASYNC_AUDIO,
)
from short_drama.ai.adapters.audio.voice_design import VOICE_DESIGN_ADAPTERS
from short_drama.ai.adapters.fal_topaz import FAL_TOPAZ_ADAPTERS
from short_drama.ai.adapters.image.registry import IMAGE_ADAPTERS
from short_drama.ai.adapters.runninghub.adapters import (
    RUNNINGHUB_ADAPTERS,
)
from short_drama.ai.adapters.text.claude_adapters import (
    CLAUDE_MESSAGES,
)
from short_drama.ai.adapters.text.gemini_adapters import (
    GEMINI_GENERATE_CONTENT,
)
from short_drama.ai.adapters.video.video_adapters import (
    VIDEO_ADAPTERS,
)
from short_drama.ai.gateway.endpoints import endpoint as endpoint

ADAPTER_TYPES = {
    **FAL_TOPAZ_ADAPTERS,
    **RUNNINGHUB_ADAPTERS,
    **dict.fromkeys(VIDEO_ADAPTERS, "video"),
    **dict.fromkeys(VOICE_DESIGN_ADAPTERS, "audio"),
    "dashscope_speech.v1": "audio",
    "openai_speech.v1": "audio",
    ASYNC_AUDIO: "audio",
    "openai_chat.v1": "text",
    "openai_responses.v1": "text",
    CLAUDE_MESSAGES: "text",
    GEMINI_GENERATE_CONTENT: "text",
    **dict.fromkeys(IMAGE_ADAPTERS, "image"),
    "dashscope_video.v1": "video",
    "modelhub_video.v1": "video",
    "minimax_video.v2": "video",
    "kling_video.v4": "video",
}


RESOLVER_VERSION = "2026-09-30.2"
