"""Static model context/output catalog (models.dev / LiteLLM) and /models probe parser."""

from urllib.parse import urlsplit

MIN_CONTEXT_WINDOW_TOKENS = 16_384
MAX_CONTEXT_WINDOW_TOKENS = 2_097_152
MIN_OUTPUT_TOKENS = 1
MAX_OUTPUT_TOKENS = 1_048_576

# Prefix-ordered table: more specific prefixes appear before broader families.
# Tuple format: (prefix, context_window_tokens, max_output_tokens)
_MODEL_FAMILY_LIMITS: tuple[tuple[str, int, int], ...] = (
    # OpenAI / GPT / Reasoning
    ("gpt-6", 1_000_000, 65_536),
    ("gpt-5", 400_000, 128_000),
    ("gpt-4.1", 1_047_576, 32_768),
    ("gpt-4o", 128_000, 16_384),
    ("gpt-4-turbo", 128_000, 4_096),
    ("o4", 200_000, 100_000),
    ("o3", 200_000, 100_000),
    ("o1", 200_000, 100_000),
    # Google Gemini
    ("gemini-3", 1_048_576, 65_536),
    ("gemini-2.5", 1_048_576, 65_536),
    ("gemini-2.0", 1_048_576, 8_192),
    ("gemini-1.5", 1_048_576, 8_192),
    # Anthropic Claude (explicit 1m variants handled before family prefixes)
    ("claude-opus-4", 200_000, 64_000),
    ("claude-sonnet-4", 200_000, 64_000),
    ("claude-haiku-4", 200_000, 64_000),
    ("claude-4", 200_000, 64_000),
    ("claude-3-7", 200_000, 64_000),
    ("claude-3.7", 200_000, 64_000),
    ("claude-3-5", 200_000, 8_192),
    ("claude-3.5", 200_000, 8_192),
    # DeepSeek
    ("deepseek-flash", 1_000_000, 65_536),
    ("deepseek-v4", 1_000_000, 65_536),
    ("deepseek-v3", 131_072, 32_768),
    ("deepseek-r1", 131_072, 32_768),
    ("deepseek-chat", 131_072, 8_192),
    ("deepseek-reasoner", 131_072, 65_536),
    # Qwen
    ("qwen3.5", 1_000_000, 32_768),
    ("qwen-long", 1_000_000, 32_768),
    ("qwen3", 262_144, 32_768),
    ("qwen-plus", 131_072, 16_384),
    ("qwen-max", 131_072, 16_384),
    ("qwen2.5", 131_072, 8_192),
    # Kimi / Moonshot, Zhipu GLM, MiniMax, Doubao
    ("kimi-k2", 262_144, 32_768),
    ("moonshot-v1-128k", 131_072, 16_384),
    ("glm-5", 200_000, 32_768),
    ("glm-4.7", 200_000, 32_768),
    ("glm-4.6", 200_000, 32_768),
    ("glm-4.5", 200_000, 32_768),
    ("glm-4", 131_072, 16_384),
    ("minimax-m2", 200_000, 32_768),
    ("minimax-m1", 1_000_000, 65_536),
    ("doubao-seed", 256_000, 32_768),
    ("doubao-1-5", 256_000, 32_768),
    ("doubao-1.5", 256_000, 32_768),
)


def _normalize_model_key(model_key: str | None) -> str:
    raw = (model_key or "").strip().lower()
    if "/" in raw:
        raw = raw.rsplit("/", 1)[-1]
    return raw


def valid_context_window(value: object) -> bool:
    return type(value) is int and MIN_CONTEXT_WINDOW_TOKENS <= value <= MAX_CONTEXT_WINDOW_TOKENS


def valid_max_output(value: object) -> bool:
    return type(value) is int and MIN_OUTPUT_TOKENS <= value <= MAX_OUTPUT_TOKENS


def lookup_model_limits(
    model_key: str | None, base_url: str | None = None
) -> tuple[int, int] | None:
    normalized = _normalize_model_key(model_key)
    if not normalized:
        return None
    if urlsplit(base_url or "").hostname == "api.deepseek.com" and normalized in {
        "deepseek-flash",
        "deepseek-v4-pro",
    }:
        return 1_000_000, 393_216
    if normalized.startswith("claude-") and ("[1m]" in normalized or normalized.endswith("-1m")):
        return 1_000_000, 64_000
    for prefix, window, output in _MODEL_FAMILY_LIMITS:
        if (
            normalized == prefix
            or normalized.startswith(f"{prefix}-")
            or normalized.startswith(f"{prefix}.")
            or normalized.startswith(f"{prefix}_")
        ):
            return window, output
    return None


def _extract_entry_limits(entry: dict) -> tuple[int | None, int | None]:
    window = None
    for key in (
        "context_window_tokens",
        "context_window",
        "context_length",
        "max_model_len",
        "inputTokenLimit",
        "max_input_tokens",
    ):
        candidate = entry.get(key)
        if valid_context_window(candidate):
            window = candidate
            break
    if window is None and isinstance(entry.get("limits"), dict):
        candidate = entry["limits"].get("context")
        if valid_context_window(candidate):
            window = candidate

    output = None
    for key in (
        "max_output_tokens",
        "max_completion_tokens",
        "outputTokenLimit",
        "max_tokens",
    ):
        candidate = entry.get(key)
        if valid_max_output(candidate):
            output = candidate
            break
    if output is None and isinstance(entry.get("limits"), dict):
        candidate = entry["limits"].get("output")
        if valid_max_output(candidate):
            output = candidate
    return window, output


def parse_probed_model_limits(payload: object, model_key: str) -> tuple[int | None, int | None]:
    """Parse context/output limits from OpenAI/vLLM/OpenRouter/Gemini /models responses."""
    if not isinstance(payload, dict):
        return None, None
    entries = payload.get("data")
    if not isinstance(entries, list):
        entries = payload.get("models")
    if not isinstance(entries, list):
        if payload.get("id") or payload.get("name"):
            entries = [payload]
        else:
            return None, None
    target_raw = (model_key or "").strip().lower()
    target_norm = _normalize_model_key(model_key)
    for item in entries:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or item.get("name") or "").strip().lower()
        if item_id == target_raw or _normalize_model_key(item_id) == target_norm:
            return _extract_entry_limits(item)
    return None, None
