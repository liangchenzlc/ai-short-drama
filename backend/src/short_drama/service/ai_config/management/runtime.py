"""宿主模型协议与加密扩展鉴权；能力缓存始终由可信已保存字段派生。"""

import json
from copy import deepcopy
from types import SimpleNamespace

from pydantic import ValidationError

from short_drama.ai.adapters.catalog import capability_fingerprint
from short_drama.ai.adapters.fal_topaz import FAL_TOPAZ_ADAPTERS
from short_drama.ai.adapters.image.ark_images import ARK_IMAGE, ark_image_capability
from short_drama.ai.adapters.image.selection import select_image_protocol
from short_drama.ai.adapters.model_protocols import PROTOCOL_ADAPTERS
from short_drama.ai.adapters.runninghub.adapters import RUNNINGHUB_ADAPTERS
from short_drama.ai.adapters.text.chat_protocols import (
    COMPATIBLE_CHAT_PROTOCOLS,
    ark_supports_thinking,
    is_ark_chat,
)
from short_drama.ai.adapters.video.ark_video import ark_video_capability
from short_drama.ai.adapters.video.config import ARK_VIDEO
from short_drama.ai.adapters.video.video_adapters import VIDEO_ADAPTERS
from short_drama.ai.model_identity import model_credential_identity
from short_drama.ai.types import GenerationError
from short_drama.core.exceptions import ConfigurationError
from short_drama.schemas.ai_config.management.runtime_profile import ModelRuntimeProfile
from short_drama.schemas.canvas.models.model_catalog import (
    MAX_SECRET_BYTES,
    CanvasChannelHeader,
    validate_channel_headers,
)


def legacy_runtime_profile(channel: dict, profile: dict) -> dict:
    values = {
        "version": 1,
        "api_format": channel.get("apiFormat", "openai"),
        "protocol": profile.get("protocol") or channel.get("interfaceType") or "unconfigured",
    }
    for key, value in (
        ("reference_asset_origin", channel.get("referenceAssetOrigin")),
        ("concurrency_limit", channel.get("concurrencyLimit")),
        ("capability_config", profile.get("capabilityConfig")),
        ("default_options", profile.get("defaultOptions")),
        ("logical_capability_spec", profile.get("logicalCapabilitySpec")),
        ("logical_capability_profiles", profile.get("logicalCapabilityProfiles")),
        ("video_capabilities_version", profile.get("videoCapabilitiesVersion")),
    ):
        if value is not None:
            values[key] = deepcopy(value)
    return ModelRuntimeProfile.model_validate(values).model_dump(mode="json", exclude_none=True)


def encrypt_runtime_credentials(secret_key: str, headers: dict[str, str], cipher) -> str | None:
    if not secret_key and not headers:
        return None
    if len(secret_key.encode("utf-8")) > MAX_SECRET_BYTES:
        raise ValueError("runtime secret key exceeds byte limit")
    values = [CanvasChannelHeader(name=name, value=value) for name, value in headers.items()]
    validate_channel_headers(values)
    normalized = {value.name: value.value.get_secret_value() for value in values}
    return cipher.encrypt(json.dumps({"secretKey": secret_key, "headers": normalized}))


def decrypt_runtime_credentials(config, cipher) -> dict:
    encrypted = getattr(config, "runtime_credentials_cipher", None)
    if encrypted is None:
        return {"secretKey": "", "headers": {}}
    try:
        value = json.loads(cipher.decrypt(encrypted))
        if not isinstance(value, dict) or set(value) != {"secretKey", "headers"}:
            raise ValueError
        if not isinstance(value["secretKey"], str) or not isinstance(value["headers"], dict):
            raise ValueError
        headers = [
            CanvasChannelHeader(name=name, value=item) for name, item in value["headers"].items()
        ]
        validate_channel_headers(headers)
        if len(value["secretKey"].encode("utf-8")) > MAX_SECRET_BYTES:
            raise ValueError
        return {
            "secretKey": value["secretKey"],
            "headers": {item.name: item.value.get_secret_value() for item in headers},
        }
    except (ValueError, TypeError, ValidationError):
        raise ConfigurationError("模型扩展凭据无法解密或格式无效，请检查配置") from None


def model_runtime_public(config, cipher, binding=None) -> dict:
    values = decrypt_runtime_credentials(config, cipher)
    return {
        "runtime_profile": deepcopy(getattr(config, "runtime_profile", None)),
        "has_secret_key": bool(values["secretKey"]),
        "headers": [
            {"name": name, "has_value": bool(value)} for name, value in values["headers"].items()
        ],
        "credential_source": "manual",
    }


def ark_text_capability(config, profile):
    snapshot = {
        "base_url": config.base_url,
        "model_key": config.model_key,
        "runtime_profile": profile,
    }
    if is_ark_chat(snapshot) and profile.get("protocol") not in {
        "openai-response",
        "claude-messages",
    }:
        return {
            "version": 1,
            "text": {
                "streaming": True,
                "thinking": ark_supports_thinking(snapshot),
                "references": {
                    "promptMaxChars": 32000,
                    "maxImages": 0,
                    "maxImageBytes": 0,
                    "maxVideos": 0,
                    "maxVideoBytes": 0,
                },
            },
        }
    return None


def canvas_model_default_capability_config(config) -> dict | None:
    """画布复用普通模型的本地适配能力，不回写或替代显式运行配置。"""
    profile = getattr(config, "runtime_profile", None) or {}
    if profile.get("capability_config") is not None:
        return None
    if config.service_type == "text":
        return ark_text_capability(config, profile)
    if config.service_type not in {"image", "video"}:
        return None
    from short_drama.ai.adapters.catalog import select_adapter
    from short_drama.ai.adapters.video.input_capabilities import video_input_capabilities

    snapshot = {key: getattr(config, key) for key in ("base_url", "model_key", "service_type")}
    snapshot["runtime_profile"] = profile
    try:
        adapter = select_adapter(snapshot)
    except GenerationError:
        return None
    if adapter == ARK_IMAGE:
        return {"version": 1, "image": ark_image_capability(config.model_key)}
    if adapter == ARK_VIDEO:
        return {"version": 1, "video": ark_video_capability(config.model_key)}
    if adapter not in {"modelhub_video.v1", "minimax_video.v2", "kling_video.v4"}:
        return None
    inputs = video_input_capabilities(snapshot, adapter)
    if not inputs["reference_images"] and not inputs["first_frame"]:
        return None
    operations = ["text_to_video", "image_to_video"]
    if inputs["reference_images"]:
        operations.append("reference_to_video")
    ratios = (
        ["21:9", "16:9", "9:16", "1:1"]
        if adapter == "kling_video.v4"
        else ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
    )
    return {
        "version": 1,
        "video": {
            "references": {"maxImages": 9 if inputs["reference_images"] else 2},
            "duration": {
                "selection": "enum",
                "values": inputs["duration_seconds"],
                "default": 10 if adapter == "kling_video.v4" else 5,
            },
            "ratios": ratios,
            "defaultRatio": "16:9",
            "resolutions": inputs["resolutions"],
            "defaultResolution": inputs["resolutions"][0],
            "operations": operations,
            "defaultOperation": "text_to_video",
        },
    }


def runtime_protocol_adapter(profile: dict, channel_key: str, model_key: str, kind: str):
    return PROTOCOL_ADAPTERS.get(profile.get("protocol"))


def resolved_runtime_capability_cache(config, channel_key: str = ""):
    derived = SimpleNamespace(
        base_url=config.base_url,
        model_key=config.model_key,
        service_type=config.service_type,
        capability_cache=deepcopy(config.capability_cache),
        runtime_profile=deepcopy(config.runtime_profile),
        apikey=config.apikey,
        runtime_credentials_cipher=config.runtime_credentials_cipher,
    )
    refresh_runtime_model(derived, channel_key)
    return derived.capability_cache


def refresh_runtime_model(config, channel_key: str = "") -> bool:
    raw = getattr(config, "runtime_profile", None)
    if raw is None:
        return False
    try:
        profile = ModelRuntimeProfile.model_validate(raw).model_dump(exclude_none=True)
    except ValidationError:
        raise GenerationError("unsupported_parameters") from None
    adapter = runtime_protocol_adapter(profile, channel_key, config.model_key, config.service_type)
    from short_drama.ai.adapters.constants import ADAPTER_TYPES

    if profile["protocol"] == "auto":
        from short_drama.ai.adapters.catalog import select_adapter

        adapter = select_adapter(
            {
                "base_url": config.base_url,
                "model_key": config.model_key,
                "service_type": config.service_type,
            }
        )
    expected_format = (
        "claude"
        if adapter == "claude_messages.v1"
        else "gemini"
        if adapter in {"gemini_images.v1", "gemini_generate_content.v1"}
        else "openai"
    )
    if (
        profile["api_format"] not in {expected_format, "auto"}
        or ADAPTER_TYPES.get(adapter) != config.service_type
    ):
        raise GenerationError("unsupported_protocol")
    identity = model_credential_identity(config)
    snapshot = {key: getattr(config, key) for key in ("base_url", "model_key", "service_type")}
    cache = {"adapter": adapter, "fingerprint": capability_fingerprint(snapshot, identity)}
    if config.service_type == "image" and adapter not in FAL_TOPAZ_ADAPTERS:
        selected = select_image_protocol({**snapshot, "runtime_profile": profile})
        cache["image_protocol"] = {
            "interface_type": selected.interface_type,
            "protocol_revision": selected.protocol_revision,
            "capabilities": selected.capabilities,
        }
    capability = profile.get("capability_config") or {}
    if adapter in RUNNINGHUB_ADAPTERS:
        cache["canvas_runninghub_workflow"] = deepcopy(profile.get("runninghub_workflow") or {})
    if adapter in VIDEO_ADAPTERS:
        cache["canvas_channel_key"] = channel_key
        if adapter == ARK_VIDEO:
            cache["canvas_video_capability"] = ark_video_capability(config.model_key)
        elif isinstance(capability.get("video"), dict):
            cache["canvas_video_capability"] = deepcopy(capability["video"])
        variants = (profile.get("default_options") or {}).get("variants")
        if variants is not None:
            cache["canvas_video_variants"] = deepcopy(variants)
    if config.service_type == "text":
        text = capability.get("text") or (ark_text_capability(config, profile) or {}).get("text")
        if isinstance(text, dict):
            cache["canvas_text_capability"] = deepcopy(text)
    if adapter in {"claude_messages.v1", "gemini_generate_content.v1"}:
        cache["canvas_text_defaults"] = deepcopy(profile.get("default_options") or {})
    if profile["protocol"] in COMPATIBLE_CHAT_PROTOCOLS:
        cache["canvas_text_protocol"] = profile["protocol"]
        cache["canvas_text_defaults"] = deepcopy(profile.get("default_options") or {})
    if config.service_type == "audio" and adapter in {"openai_speech.v1", "canvas_async_audio.v1"}:
        cache["canvas_audio_defaults"] = deepcopy(profile.get("default_options") or {})
    if config.capability_cache == cache:
        return False
    config.capability_cache = cache
    return True
