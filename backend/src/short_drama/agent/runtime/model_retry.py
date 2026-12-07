"""Bounded model-only recovery; accepted or uncertain business work is never replayed."""

import asyncio

from langchain.agents.middleware import ModelRetryMiddleware
from langchain_core.messages import SystemMessage

from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.tools.contracts import (
    CANVAS_TOOL,
    STANDARD_ASSETS_TOOL,
    STANDARD_STORYBOARD_TOOL,
    STANDARD_WRITING_TOOL,
)


def retryable_model_output(error):
    return (
        isinstance(error, AgentGatewayError)
        and not error.accepted_unknown
        and error.requests > 0
        and error.code == "agent_provider_rate_limited"
        and error.http_status == 429
        and error.retry_after is not None
        and error.retry_after <= 60
    )


def _invalid_tool_call_hint(error: AgentGatewayError) -> str:
    parts = ["上一轮工具参数不是有效 JSON，相关工具均未执行。"]
    hints = tuple(dict.fromkeys(getattr(error, "invalid_tool_hints", ()) or ()))
    invalid_tools = tuple(dict.fromkeys(name for name in (error.invalid_tools or ()) if name))
    if hints:
        parts.append("；".join(hints[:2]) + "。")
    elif invalid_tools:
        parts.append(f"出错工具：{', '.join(invalid_tools[:3])}。")
    parts.append(
        "本轮禁止并行调用多个工具，只提交 1 个更小的有效调用，并核对每层 {} 与 [] 正确闭合。"
    )
    if STANDARD_WRITING_TOOL in error.invalid_tools:
        parts.append(
            f"{STANDARD_WRITING_TOOL} 每次只执行 1 个动作；写入故事文档或长分集时"
            "单次仅写 1~2 个字段（如先写 logline 与 synopsis，其余字段下一轮再写），"
            "并省略默认值 allow_clear。"
        )
    if STANDARD_STORYBOARD_TOOL in error.invalid_tools:
        parts.append(
            "只保存下一镜；不重复已保存批次。新建填 values.duration_ms，修改填 patch.duration_ms。"
        )
    if STANDARD_ASSETS_TOOL in error.invalid_tools or CANVAS_TOOL in error.invalid_tools:
        parts.append("每次只提交 1 个主体、素材或节点动作，缩短单次文本字段后再试。")
    return "".join(parts)


class ModelRecoveryMiddleware(ModelRetryMiddleware):
    def __init__(self):
        super().__init__(
            max_retries=2, retry_on=retryable_model_output, on_failure="error", initial_delay=0
        )

    async def awrap_model_call(self, request, handler):
        attempts = 0
        correction = None

        async def attempt(actual):
            nonlocal attempts, correction
            attempts += 1
            if correction is not None:
                actual = actual.override(system_message=correction)
            try:
                return await handler(actual)
            except AgentGatewayError as error:
                if (
                    correction is None
                    and error.code == "invalid_agent_tool_calls"
                    and error.requests > 0
                    and not error.accepted_unknown
                ):
                    hint = _invalid_tool_call_hint(error)
                    system = actual.system_message.content if actual.system_message else ""
                    content = (
                        [*system, {"type": "text", "text": hint}]
                        if isinstance(system, list)
                        else f"{system}\n{hint}".strip()
                    )
                    correction = SystemMessage(content=content)
                    return await handler(actual.override(system_message=correction))
                if (
                    attempts <= self.max_retries
                    and retryable_model_output(error)
                    and error.retry_after
                ):
                    await asyncio.sleep(error.retry_after)
                raise

        return await super().awrap_model_call(request, attempt)
