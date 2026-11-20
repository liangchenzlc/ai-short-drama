"""Bounded model-only recovery; accepted or uncertain business work is never replayed."""

import asyncio

from langchain.agents.middleware import ModelRetryMiddleware

from short_drama.agent.gateway.contracts import AgentGatewayError


def retryable_model_output(error):
    return (
        isinstance(error, AgentGatewayError)
        and not error.accepted_unknown
        and error.requests > 0
        and (
            error.code == "invalid_agent_tool_calls"
            or (
                error.code == "agent_provider_rate_limited"
                and error.http_status == 429
                and error.retry_after is not None
                and error.retry_after <= 60
            )
        )
    )


class ModelRecoveryMiddleware(ModelRetryMiddleware):
    def __init__(self):
        super().__init__(
            max_retries=2, retry_on=retryable_model_output, on_failure="error", initial_delay=0
        )

    async def awrap_model_call(self, request, handler):
        attempts = 0

        async def attempt(actual):
            nonlocal attempts
            attempts += 1
            try:
                return await handler(actual)
            except AgentGatewayError as error:
                if (
                    attempts <= self.max_retries
                    and retryable_model_output(error)
                    and error.retry_after
                ):
                    await asyncio.sleep(error.retry_after)
                raise

        return await super().awrap_model_call(request, attempt)
