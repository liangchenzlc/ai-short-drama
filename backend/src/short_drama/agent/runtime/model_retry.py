"""Bounded model-only retry; never mutates system prompts or breaks prompt cache."""

import asyncio

from langchain.agents.middleware import ModelRetryMiddleware

from short_drama.agent.gateway.contracts import AgentGatewayError


def _retryable_rate_limit(error) -> bool:
    return (
        isinstance(error, AgentGatewayError)
        and not error.accepted_unknown
        and bool(error.requests)
        and error.code == "agent_provider_rate_limited"
        and error.http_status == 429
        and error.retry_after is not None
        and error.retry_after <= 60
    )


def retryable_model_output(error) -> bool:
    if not (isinstance(error, AgentGatewayError) and not error.accepted_unknown and error.requests):
        return False
    if error.code == "invalid_agent_tool_calls":
        return True
    return _retryable_rate_limit(error)


class ModelRecoveryMiddleware(ModelRetryMiddleware):
    def __init__(self):
        super().__init__(
            max_retries=2, retry_on=_retryable_rate_limit, on_failure="error", initial_delay=0
        )

    async def awrap_model_call(self, request, handler):
        attempts = 0
        invalid_retried = False

        async def attempt(actual):
            nonlocal attempts, invalid_retried
            attempts += 1
            try:
                return await handler(actual)
            except AgentGatewayError as error:
                if error.code == "invalid_agent_tool_calls":
                    if not retryable_model_output(error) or invalid_retried:
                        raise
                    invalid_retried = True
                    return await handler(actual)
                if (
                    attempts <= self.max_retries
                    and _retryable_rate_limit(error)
                    and error.retry_after
                ):
                    await asyncio.sleep(error.retry_after)
                raise

        return await super().awrap_model_call(request, attempt)
