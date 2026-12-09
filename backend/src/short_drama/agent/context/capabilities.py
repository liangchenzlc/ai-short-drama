"""Input declarations are hints; actual requests reveal model compatibility."""

from short_drama.agent.context.budget import (
    CONTEXT_TOKENS,
    MIN_ASSISTANT_OUTPUT_TOKENS,
    OUTPUT_BUDGET_RESERVE,
    input_limit,
)
from short_drama.agent.context.model_catalog import (
    lookup_model_limits,
    valid_context_window,
    valid_max_output,
)
from short_drama.agent.gateway.inputs import select_protocol
from short_drama.ai.types import GenerationError
from short_drama.core.exceptions import WorkflowError

DEFAULT_MAX_OUTPUT_TOKENS = 32_768
SUMMARIZATION_OUTPUT_TOKENS = 2_048
CONVERSATION_TITLE_OUTPUT_TOKENS = 1_024

COMPACTION_TRIGGER_RATIO = 0.85
COMPACTION_SOFT_TRIGGER_TOKENS = 400_000
COMPACTION_MIN_HEADROOM_TOKENS = 24_000
COMPACTION_KEEP_RATIO = 0.22
COMPACTION_MIN_KEEP_TOKENS = 24_000
COMPACTION_MAX_KEEP_TOKENS = 80_000

_IDENTITY_FIELDS = ("row_version", "model_key", "base_url", "credential_identity")


def compaction_trigger_tokens(*, fixed: int, limit: int) -> int:
    ratio_target = fixed + int(max(0, limit - fixed) * COMPACTION_TRIGGER_RATIO)
    soft_target = max(fixed + COMPACTION_MIN_HEADROOM_TOKENS, COMPACTION_SOFT_TRIGGER_TOKENS)
    return min(limit, ratio_target, soft_target)


def compaction_keep_tokens(*, fixed: int, limit: int) -> int:
    available = max(0, limit - fixed)
    scaled = min(
        COMPACTION_MAX_KEEP_TOKENS,
        max(COMPACTION_MIN_KEEP_TOKENS, int(available * COMPACTION_KEEP_RATIO)),
    )
    return min(limit, fixed + min(scaled, available // 2))


def _matches_identity(record: object, snapshot: dict) -> bool:
    return isinstance(record, dict) and all(
        record.get(field) == snapshot.get(field) for field in _IDENTITY_FIELDS
    )


def context_profile(snapshot):
    cache = snapshot.get("capability_cache") or {}
    declaration = cache.get("agent_inputs")
    declared_valid = _matches_identity(declaration, snapshot)
    probed = cache.get("agent")
    probed_valid = _matches_identity(probed, snapshot)
    catalog = lookup_model_limits(snapshot.get("model_key"), snapshot.get("base_url"))

    if declared_valid and valid_context_window(declaration.get("context_window_tokens")):
        window, window_evidence = declaration["context_window_tokens"], "declared"
    elif probed_valid and valid_context_window(probed.get("probed_context_window_tokens")):
        window, window_evidence = probed["probed_context_window_tokens"], "probed"
    elif catalog is not None:
        window, window_evidence = catalog[0], "catalog"
    else:
        window, window_evidence = CONTEXT_TOKENS, "platform_default"

    if declared_valid and valid_max_output(declaration.get("max_output_tokens")):
        output, output_evidence = declaration["max_output_tokens"], "declared"
    elif probed_valid and valid_max_output(probed.get("probed_max_output_tokens")):
        output, output_evidence = probed["probed_max_output_tokens"], "probed"
    elif catalog is not None:
        output, output_evidence = catalog[1], "catalog"
    else:
        output, output_evidence = DEFAULT_MAX_OUTPUT_TOKENS, "platform_default"

    return {
        "context_window_tokens": window,
        "context_window_evidence": window_evidence,
        "max_output_tokens": output,
        "output_capacity_evidence": output_evidence,
    }


def budget_output_reserve(snapshot, source, requested=None) -> int:
    """Output token buffer reserved solely for input-window budget accounting."""
    profile = context_profile(snapshot)
    window = profile["context_window_tokens"]
    ceiling = max(MIN_ASSISTANT_OUTPUT_TOKENS, input_limit(0, context_window=window) - 1024)
    if source == "summarization":
        target = SUMMARIZATION_OUTPUT_TOKENS
    elif source == "conversation_title":
        target = CONVERSATION_TITLE_OUTPUT_TOKENS
    else:
        target = min(
            OUTPUT_BUDGET_RESERVE,
            max(MIN_ASSISTANT_OUTPUT_TOKENS, input_limit(0, context_window=window) // 4),
        )
    if requested is not None:
        target = min(target, requested)
    return min(ceiling, max(1, target))


def request_output_tokens(snapshot, source, requested=None) -> int | None:
    """Wire max_tokens sent to the provider; None omits the cap on OpenAI protocols."""
    profile = context_profile(snapshot)
    ceiling = max(
        MIN_ASSISTANT_OUTPUT_TOKENS,
        input_limit(0, context_window=profile["context_window_tokens"]) - 1024,
    )
    capacity = min(profile["max_output_tokens"], ceiling)
    if source == "summarization":
        limit = min(capacity, SUMMARIZATION_OUTPUT_TOKENS)
        return min(limit, requested) if requested is not None else limit
    if source == "conversation_title":
        limit = min(capacity, CONVERSATION_TITLE_OUTPUT_TOKENS)
        return min(limit, requested) if requested is not None else limit
    if requested is not None:
        cap = ceiling if profile["output_capacity_evidence"] == "platform_default" else capacity
        return min(cap, requested)
    try:
        protocol = select_protocol(snapshot)
    except (GenerationError, KeyError, TypeError):
        protocol = None
    if protocol == "claude_messages.v1":
        return capacity
    return None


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
    declaration = (snapshot.get("capability_cache") or {}).get("agent_inputs")
    if _matches_identity(declaration, snapshot):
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
