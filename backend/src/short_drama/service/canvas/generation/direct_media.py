from short_drama.ai import GenerationError, capabilities, select_adapter
from short_drama.ai.adapters.audio.canvas_audio import ASYNC_AUDIO
from short_drama.ai.adapters.constants import ADAPTER_TYPES
from short_drama.ai.adapters.fal_topaz import FAL_TOPAZ_ADAPTERS
from short_drama.ai.adapters.image.registry import IMAGE_ADAPTERS
from short_drama.ai.adapters.runninghub.adapters import RUNNINGHUB_ADAPTERS
from short_drama.ai.model_identity import model_credential_identity
from short_drama.service.ai_config.management.runtime import canvas_model_default_capability_config

AUDIO_ADAPTERS = {"openai_speech.v1", ASYNC_AUDIO}


def model_snapshot(model):
    return dict(
        service_type=model.service_type,
        base_url=model.base_url,
        model_key=model.model_key,
        runtime_profile=model.runtime_profile,
        capability_cache=model.capability_cache,
        credential_identity=model_credential_identity(model),
    )


def direct_media_adapter(model):
    """Only protocols reachable from an ordinary native media generator, not editor tools."""
    if not model.enabled or not model.apikey or model.service_type == "text":
        return None
    try:
        adapter = select_adapter(model_snapshot(model))
    except GenerationError:
        return None
    allowed = {
        "image": IMAGE_ADAPTERS,
        "video": {
            a
            for a, kind in ADAPTER_TYPES.items()
            if kind == "video" and a not in FAL_TOPAZ_ADAPTERS and a not in RUNNINGHUB_ADAPTERS
        },
        "audio": AUDIO_ADAPTERS,
    }
    return adapter if adapter in allowed.get(model.service_type, ()) else None


def direct_media_profile(model):
    profile = dict(model.runtime_profile or {})
    if profile.get("capability_config") is None:
        profile["capability_config"] = canvas_model_default_capability_config(model)
    if not profile["capability_config"]:
        inputs = capabilities(model_snapshot(model))
        if model.service_type == "image" and inputs.get("reference_images"):
            profile["capability_config"] = {"image": {"references": {"maxImages": 12}}}
    return profile
