"""The same native SDK construction and binding for projection and real sending."""

from copy import deepcopy
from functools import cached_property

from langchain_anthropic import ChatAnthropic
from langchain_core.messages.utils import convert_to_openai_messages
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_openai import ChatOpenAI
from pydantic import Field

from short_drama.agent.context.capabilities import context_profile, request_output_tokens
from short_drama.agent.gateway.deepseek import DeepSeekChatModel
from short_drama.agent.gateway.inputs import is_deepseek, select_protocol
from short_drama.ai.adapters.text.chat_protocols import ark_supports_thinking, is_ark_chat


class ProtectedAnthropic(ChatAnthropic):
    # The pinned Anthropic integration has no public HTTP-client injection point.
    protected_client: object = Field(exclude=True)

    @cached_property
    def _async_client(self):
        return self.protected_client


def native_model(snapshot, *, output_tokens, provider=None, secret="not-configured", timeout=120):
    protocol = select_protocol(snapshot)
    if protocol == "claude_messages.v1":
        max_tokens = (
            output_tokens
            if output_tokens is not None
            else context_profile(snapshot)["max_output_tokens"]
        )
        return ProtectedAnthropic(
            model=snapshot["model_key"],
            api_key=secret or "not-configured",
            max_tokens=max_tokens,
            max_retries=0,
            timeout=timeout,
            protected_client=provider if provider is not None else object(),
        )
    model_class = (
        DeepSeekChatModel if protocol == "openai_chat.v1" and is_deepseek(snapshot) else ChatOpenAI
    )
    return model_class(
        model=snapshot["model_key"],
        api_key=secret or "not-configured",
        base_url=snapshot["base_url"],
        # Sync execution is never used; projection needs no network clients at all.
        client=object(),
        root_client=object(),
        root_async_client=provider if provider is not None else object(),
        async_client=provider.chat.completions if provider is not None else object(),
        max_retries=0,
        max_tokens=output_tokens,
        use_responses_api=protocol == "openai_responses.v1",
        use_previous_response_id=False,
        store=None if protocol == "openai_chat.v1" and is_ark_chat(snapshot) else False,
        stream_usage=True,
    )


def bind_request(model, snapshot, *, source, tools=(), **settings):
    protocol = select_protocol(snapshot)
    choice = settings.get("tool_choice")
    if protocol == "openai_chat.v1" and is_ark_chat(snapshot) and ark_supports_thinking(snapshot):
        # Stateless tool turns cannot replay the encrypted reasoning required by Ark thinking.
        settings["extra_body"] = {
            **settings.get("extra_body", {}),
            "thinking": {"type": "disabled"},
        }
    elif is_deepseek(snapshot) and (
        protocol == "openai_chat.v1"
        and source in {"summarization", "conversation_title"}
        or protocol == "openai_responses.v1"
        and choice
        and choice not in ("auto", "none")
    ):
        settings["extra_body"] = {
            **settings.get("extra_body", {}),
            "thinking": {"type": "disabled"},
        }
    return model.bind_tools(tools, **settings) if tools else model.bind(**settings)


def project_request(
    snapshot,
    messages,
    *,
    tools=(),
    settings=None,
    source="assistant",
    output_tokens=None,
    stream=False,
    model=None,
):
    settings = dict(settings or {})
    amount = request_output_tokens(
        snapshot, source, settings.pop("agent_output_tokens", output_tokens)
    )
    model = model or native_model(snapshot, output_tokens=amount)
    runnable = bind_request(model, snapshot, source=source, tools=tools, **settings)
    options = {**runnable.kwargs, "stream": stream}
    if not stream and select_protocol(snapshot) == "claude_messages.v1":
        options.pop("stream")
    if stream and select_protocol(snapshot) == "openai_chat.v1":
        options["stream_options"] = {"include_usage": True}
    # This is the only private SDK projection API; wire contract tests pin its behavior.
    payload = model._get_request_payload(deepcopy(messages), **options)
    extra = payload.pop("extra_body", {})
    return {**payload, **extra}


def project_model_input(
    model, messages, *, tools=(), settings=None, source="assistant", output_tokens=None
):
    callbacks = getattr(model, "model_callbacks", None)
    project = getattr(callbacks, "project_input", None)
    options = dict(
        tools=tools,
        settings=settings,
        source=source,
        output_tokens=output_tokens,
        stream=getattr(callbacks, "stream", False),
    )
    if project is not None:
        return project(messages, **options)
    snapshot = getattr(model, "snapshot", None)
    if snapshot is not None:
        return project_request(snapshot, messages, **options)
    # Framework-only models without a provider snapshot use the generic text estimate.
    return {
        "messages": convert_to_openai_messages(messages),
        "tools": [convert_to_openai_tool(tool) for tool in tools],
        **({"max_tokens": output_tokens} if output_tokens is not None else {}),
    }
