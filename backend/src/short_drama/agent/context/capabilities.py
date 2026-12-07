"""Input declarations are hints; actual requests reveal model compatibility."""

from urllib.parse import urlsplit

from short_drama.agent.context.budget import input_limit
from short_drama.agent.gateway.inputs import select_protocol
from short_drama.ai.types import GenerationError
from short_drama.core.exceptions import WorkflowError

COMPACTION_SOFT_TRIGGER_TOKENS = 64_000
COMPACTION_MIN_HEADROOM_TOKENS = 24_000
COMPACTION_SOFT_KEEP_TOKENS = 20_000
COMPACTION_MIN_KEEP_HEADROOM_TOKENS = 10_000


def compaction_trigger_tokens(*, fixed: int, limit: int) -> int:
    ratio_target = fixed + int((limit - fixed) * 0.7)
    soft_target = max(fixed + COMPACTION_MIN_HEADROOM_TOKENS, COMPACTION_SOFT_TRIGGER_TOKENS)
    return min(limit, ratio_target, soft_target)


def compaction_keep_tokens(*, fixed: int, limit: int) -> int:
    ratio_target = fixed + int((limit - fixed) * 0.25)
    soft_target = max(fixed + COMPACTION_MIN_KEEP_HEADROOM_TOKENS, COMPACTION_SOFT_KEEP_TOKENS)
    return min(limit, ratio_target, soft_target)


def context_profile(snapshot):
    declaration = (snapshot.get("capability_cache") or {}).get("agent_inputs") or {}
    valid = all(
        declaration.get(field) == snapshot.get(field)
        for field in ("row_version", "model_key", "base_url", "credential_identity")
    )
    official = urlsplit(
        snapshot.get("base_url") or ""
    ).hostname == "api.deepseek.com" and snapshot.get("model_key") in {
        "deepseek-flash",
        "deepseek-v4-pro",
    }
    window = declaration.get("context_window_tokens")
    declared_window = valid and type(window) is int and 16384 <= window <= 1048576
    output = declaration.get("max_output_tokens")
    declared_output = valid and type(output) is int and 1 <= output <= 1048576
    return {
        "context_window_tokens": window if declared_window else 1_000_000 if official else 65536,
        "context_window_evidence": (
            "declared"
            if declared_window
            else "official_profile"
            if official
            else "platform_default"
        ),
        "max_output_tokens": output if declared_output else 393_216 if official else 8192,
        "output_capacity_evidence": (
            "declared"
            if declared_output
            else "official_profile"
            if official
            else "platform_default"
        ),
    }


def request_output_tokens(snapshot, source, requested=None):
    profile = context_profile(snapshot)
    # 声明的输出上限也要为工具、安全预留和实际输入留出空间。
    ceiling = input_limit(0, context_window=profile["context_window_tokens"]) - 1024
    capacity = min(profile["max_output_tokens"], ceiling)
    auxiliary_limit = {
        "summarization": 8192,
        "conversation_title": 1024,
    }.get(source)
    if auxiliary_limit is not None:
        return min(capacity, 8192, requested if requested is not None else auxiliary_limit)
    if requested is None:
        return capacity
    if profile["output_capacity_evidence"] == "platform_default":
        # 未知模型的 8192 是初值；恢复可逐步放大。
        capacity = ceiling
    return min(capacity, requested)


def input_capabilities(snapshot):
    try:
        protocol = select_protocol(snapshot)
    except (GenerationError, KeyError, TypeError):
        return {
            **context_profile(snapshot),
            "text": True,
            "image": False,
            "audio": False,
            "video": "unsupported",
            "evidence": "text_only",
        }
    declaration = (snapshot.get("capability_cache") or {}).get("agent_inputs") or {}
    valid = all(
        declaration.get(field) == snapshot.get(field)
        for field in ("row_version", "model_key", "base_url", "credential_identity")
    )
    if valid:
        image, audio, evidence = (
            declaration.get("image") is True,
            declaration.get("audio") is True and protocol == "openai_chat.v1",
            "declared",
        )
    else:
        image = True
        audio = protocol == "openai_chat.v1"
        evidence = "runtime"
    return {
        **context_profile(snapshot),
        "text": True,
        "image": image,
        "audio": audio,
        "video": "sampled_frames" if image else "unsupported",
        "evidence": evidence,
    }


def require_resource_modality(kind, metadata, capabilities, *, video_audio="include"):
    if (
        kind == "audio"
        and not capabilities["audio"]
        or kind in {"image", "video"}
        and not capabilities["image"]
        or kind == "video"
        and metadata.get("has_audio", True)
        and video_audio != "visual_only"
        and not capabilities["audio"]
    ):
        raise WorkflowError("agent_resource_modality", "模型不支持所需媒体理解模态", 422)
