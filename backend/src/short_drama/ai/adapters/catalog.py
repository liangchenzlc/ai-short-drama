import hashlib
import json
from urllib.parse import urlsplit

from short_drama.ai.adapters.audio.voice_design import VOICE_DESIGN_ADAPTERS
from short_drama.ai.adapters.constants import ADAPTER_TYPES, RESOLVER_VERSION
from short_drama.ai.adapters.fal_topaz import FAL_TOPAZ_ADAPTERS, fal_topaz_model
from short_drama.ai.adapters.image.selection import select_image_protocol
from short_drama.ai.adapters.model_protocols import PROTOCOL_ADAPTERS
from short_drama.ai.gateway.endpoints import endpoint as endpoint
from short_drama.ai.gateway.transport import validated_url
from short_drama.ai.types import GenerationError


def capability_fingerprint(snapshot, credential_identity):
    """credential_identity is a hash of the stored ciphertext, never the plaintext key."""
    value = [
        validated_url(snapshot["base_url"].strip()).rstrip("/"),
        snapshot.get("model_key"),
        snapshot.get("service_type"),
        credential_identity,
        RESOLVER_VERSION,
    ]
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def select_adapter(snapshot):
    parts = urlsplit(validated_url(snapshot["base_url"].strip()))
    kind = snapshot.get("service_type")
    profile = snapshot.get("runtime_profile") or {}
    protocol = PROTOCOL_ADAPTERS.get(profile.get("protocol"))
    if parts.hostname == "queue.fal.run" or protocol in FAL_TOPAZ_ADAPTERS:
        fal_topaz_model(snapshot)
        return f"fal_topaz_{kind}.v1"
    if kind != "image" and profile.get("protocol") not in {None, "auto"}:
        adapter = PROTOCOL_ADAPTERS.get(profile["protocol"])
        if ADAPTER_TYPES.get(adapter) != kind:
            raise GenerationError("unsupported_protocol")
        return adapter
    cache = snapshot.get("capability_cache")
    identity = snapshot.get("credential_identity")
    if isinstance(cache, dict) and isinstance(identity, str):
        cached_adapter = cache.get("adapter")
        if (
            cached_adapter not in VOICE_DESIGN_ADAPTERS
            and ADAPTER_TYPES.get(cached_adapter) == kind
            and cache.get("fingerprint") == capability_fingerprint(snapshot, identity)
        ):
            return cached_adapter
    host, path = parts.hostname, parts.path.rstrip("/")
    ark = host.endswith(".volces.com") or "/api/v3/contents/generations" in path
    dashscope = (
        host
        in {
            "dashscope.aliyuncs.com",
            "dashscope-intl.aliyuncs.com",
            "dashscope-us.aliyuncs.com",
        }
        or host.endswith(".maas.aliyuncs.com")
        or "/api/v1/services/aigc/" in path
    )
    if kind == "audio":
        if (
            dashscope
            and "/compatible-mode" not in path
            and (
                snapshot.get("model_key", "").startswith("cosyvoice-")
                or path.endswith("/services/audio/tts/SpeechSynthesizer")
            )
        ):
            return "dashscope_speech.v1"
        if host == "api.openai.com":
            return "openai_speech.v1"
        raise GenerationError("unsupported_protocol")
    if kind == "text":
        if host == "api.anthropic.com":
            return "claude_messages.v1"
        return "openai_responses.v1" if path.endswith("/responses") else "openai_chat.v1"
    if kind == "image":
        return select_image_protocol(snapshot).adapter_id
    if kind == "video":
        if host in {"api-beijing.klingai.com", "api-singapore.klingai.com"}:
            return "kling_video.v4"
        if host in {"api.minimax.io", "api.minimaxi.com"}:
            return "minimax_video.v2"
        if host == "api.modelhub.cc":
            return "modelhub_video.v1"
        if ark:
            return "ark_video.v1"
        if dashscope:
            return "dashscope_video.v1"
    raise GenerationError("unsupported_protocol")


def _unsupported():
    raise GenerationError("unsupported_parameters")
