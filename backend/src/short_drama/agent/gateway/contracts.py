"""正式模型调用、能力证据与安全错误契约。"""

import json
import math
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from importlib.metadata import version
from typing import Any, Literal

from short_drama.ai.types import GenerationError

FRAMEWORK_VERSION = f"langchain-core:{version('langchain-core')}"


MAX_REQUEST_BYTES = 8 * 1024**2


MAX_TOOLS = 32


class AgentGatewayError(GenerationError):
    """A safe error whose acceptance flag never authorizes automatic resubmission."""

    def __init__(
        self,
        code,
        *,
        requests=0,
        accepted_unknown=False,
        http_status=None,
        context_budget=None,
        retry_after=None,
        invalid_tools=(),
        invalid_tool_hints=(),
    ):
        self.requests = requests
        self.context_budget = context_budget
        self.invalid_tools = invalid_tools
        self.invalid_tool_hints = invalid_tool_hints
        super().__init__(
            code,
            accepted_unknown=accepted_unknown,
            http_status=http_status,
            retry_after=retry_after,
        )


def provider_failure_code(status, content):
    if status in {401, 403}:
        return "agent_provider_authentication"
    if status >= 500 or status == 408:
        return "agent_provider_unknown"
    try:
        payload = json.loads(content[:65536])
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        details = " ".join(str(error.get(key, "")) for key in ("code", "type", "message")).lower()
    except (ValueError, TypeError, AttributeError):
        details = ""
    if (
        status == 402
        or status == 429
        and any(
            word in details
            for word in (
                "insufficient_quota",
                "quota_exceeded",
                "insufficient balance",
                "billing_hard_limit_reached",
            )
        )
    ):
        return "agent_provider_quota_exhausted"
    if status == 429:
        return "agent_provider_rate_limited"
    if any(
        phrase in details
        for phrase in (
            "context_length_exceeded",
            "maximum context length",
            "context length exceeded",
            "prompt is too long",
            "input is too long",
            "too many tokens",
            "exceeds the context window",
            "request exceeds the maximum size",
        )
    ):
        return "agent_provider_context_exceeded"
    if any(
        word in details
        for word in (
            "insufficient tool messages",
            "must be followed by tool messages",
            "tool_call_id",
            "tool_use_id",
            "reasoning_content",
        )
    ):
        return "agent_provider_protocol_error"
    unsupported = any(word in details for word in ("not support", "unsupported", "not allowed"))
    if "thinking" in details and "tool_choice" in details and unsupported:
        return "agent_tool_choice_conflict"
    if unsupported:
        if any(word in details for word in ("tool", "function_call")):
            return "agent_tools_unsupported"
        if any(word in details for word in ("audio", "input_audio")):
            return "agent_audio_input_unsupported"
        if any(word in details for word in ("image", "vision")):
            return "agent_image_input_unsupported"
    return "agent_provider_rejected"


def retry_after_seconds(headers):
    value = next((value for key, value in headers.items() if key.lower() == "retry-after"), None)
    if value is None:
        return 1.0
    try:
        delay = float(value)
    except (TypeError, ValueError):
        try:
            delay = parsedate_to_datetime(value).timestamp() - datetime.now(UTC).timestamp()
        except (TypeError, ValueError, OverflowError):
            return 1.0
    return max(0.001, delay) if math.isfinite(delay) else 61.0


@dataclass(frozen=True)
class AgentCapabilityEvidence:
    protocol: str
    tool_calling: bool
    tool_result_continuation: bool
    streaming: Literal["verified", "not_tested"] = "not_tested"
    requests: int = 0
    framework_version: str = FRAMEWORK_VERSION
    probed_context_window_tokens: int | None = None
    probed_max_output_tokens: int | None = None


@dataclass(frozen=True, repr=False)
class ModelCallbacks:
    settings: Any
    before_send: Callable[[dict], Awaitable[None]] | None = None
    save_raw: Callable[[dict], Awaitable[None]] | None = None
    usage: Callable[[dict], Awaitable[None]] | None = None
    error: Callable[[dict], Awaitable[None]] | None = None
    on_text_delta: Callable[[str], Awaitable[None]] | None = None
    on_model_content: Callable[[dict], Awaitable[None]] | None = None
    hydrate: Callable[[list], Awaitable[tuple]] | None = None
    project_input: Callable[..., dict] | None = None
    input_scope: Callable[[list], AbstractContextManager[None]] | None = None
    max_output_tokens: int | None = None
    timeout_seconds: float = 120
    stream: bool = True
    resources: tuple = ()
    tool_results: dict | None = None
    request: dict | None = None
    raw: dict | None = None
