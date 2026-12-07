"""Small, provider-independent generation boundary; never retain raw responses."""

import math
import re
from dataclasses import dataclass, field
from typing import Literal

_SAFE_PROVIDER_CODE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class GenerationError(Exception):
    def __init__(
        self,
        code: str,
        message=None,
        *,
        accepted_unknown=False,
        retryable=False,
        protocol_mismatch=False,
        http_status=None,
        retry_after=None,
        provider_code=None,
    ):
        self.code = code
        self.accepted_unknown = accepted_unknown
        self.retryable = retryable
        self.protocol_mismatch = protocol_mismatch
        self.http_status = (
            http_status if type(http_status) is int and 100 <= http_status <= 599 else None
        )
        self.retry_after = (
            retry_after
            if type(retry_after) in {int, float} and math.isfinite(retry_after) and retry_after > 0
            else None
        )
        self.provider_code = (
            provider_code
            if isinstance(provider_code, str) and _SAFE_PROVIDER_CODE.fullmatch(provider_code)
            else None
        )
        # Caller-controlled URLs, credentials, upstream messages and bodies are never included.
        super().__init__(f"Generation request failed: {code}")


@dataclass
class GenerationResult:
    status: Literal["submitted", "succeeded", "failed"]
    adapter: str
    provider_task_id: str | None = None
    text: str | None = None
    outputs: list[dict] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    finish_reason: str | None = None
    error: dict | None = None
    resolved_parameters: dict = field(default_factory=dict)
    voice: dict = field(default_factory=dict)
    reasoning: str | None = None
    tool_calls: list[dict] = field(default_factory=list)
