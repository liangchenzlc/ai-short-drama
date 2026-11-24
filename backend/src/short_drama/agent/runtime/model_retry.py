"""Bounded model-only recovery; accepted or uncertain business work is never replayed."""

import asyncio

from langchain.agents.middleware import ModelRetryMiddleware
from langchain_core.messages import SystemMessage

from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.tools.contracts import STANDARD_TOOL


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
                    hint = (
                        "上一轮工具参数不是有效 JSON，相关工具均未执行。只提交一个更小的有效调用。"
                    )
                    if STANDARD_TOOL in error.invalid_tools:
                        hint += (
                            "只保存下一镜及其设置；不重复已保存批次。"
                            "新建填 values.duration_ms，修改填 patch.duration_ms。"
                        )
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
