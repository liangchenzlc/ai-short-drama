"""Volcengine's text-prompt voice design contract (not speech synthesis)."""

from uuid import uuid4

from short_drama.ai.gateway.endpoints import endpoint
from short_drama.ai.types import GenerationError, GenerationResult

DASHSCOPE_VOICE_DESIGN = "dashscope_voice_design.v1"
VOLC_VOICE_DESIGN = "volc_voice_design.v1"
VOICE_DESIGN_ADAPTERS = frozenset({DASHSCOPE_VOICE_DESIGN, VOLC_VOICE_DESIGN})
VOLC_VOICE_DESIGN_INTERFACE = "volcengine-voice-design"
VOLC_VOICE_DESIGN_MODEL = "Doubao-Seed-VoiceDesign-1.0"


def build_volc_voice_design(snapshot, value):
    if snapshot["model_key"] != VOLC_VOICE_DESIGN_MODEL:
        raise GenerationError("unsupported_voice_design")
    speaker = value.get("speaker_id", "").strip()
    if not speaker:
        raise GenerationError("voice_design_speaker_required")
    prompt, preview = value["voice_prompt"].strip(), value["preview_text"].strip()
    if len(prompt) > 200:
        raise GenerationError("voice_design_prompt_too_long")
    return (
        endpoint(snapshot["base_url"], "/tts/voice_design", VOLC_VOICE_DESIGN),
        {"X-Api-Request-Id": str(uuid4())},
        {"speaker_id": speaker, "text": preview, "prompt": {"text_prompt": prompt}},
    )


def parse_volc_voice_design(body, *, submitted):
    if not isinstance(body, dict):
        raise GenerationError("invalid_response", accepted_unknown=submitted)
    status = body.get("status")
    if body.get("code") or status in (0, 3):
        return GenerationResult("failed", VOLC_VOICE_DESIGN, error={"code": "voice_design_failed"})
    audio, speaker = body.get("demo_audio"), body.get("speaker_id")
    if status == 1 or (status in (2, 4) and not audio):
        # shortcut: the design API does not document a per-request query; poll when it does.
        raise GenerationError("voice_design_preview_pending", accepted_unknown=submitted)
    if (
        status not in (2, 4)
        or not isinstance(audio, str)
        or not isinstance(speaker, str)
        or not 1 <= len(speaker) <= 255
    ):
        raise GenerationError("invalid_response", accepted_unknown=submitted)
    return GenerationResult(
        "succeeded",
        VOLC_VOICE_DESIGN,
        outputs=[{"url": audio, "media_type": "audio"}],
        voice={"voice_id": speaker, "target_model": VOLC_VOICE_DESIGN_MODEL},
    )
