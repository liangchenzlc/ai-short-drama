"""Protocol invariants at the final SDK request boundary, before admission."""

import logging

from short_drama.agent.gateway.contracts import AgentGatewayError

logger = logging.getLogger(__name__)


def validate_request(protocol, body):
    validators = {
        "openai_chat.v1": _chat,
        "openai_responses.v1": _responses,
        "claude_messages.v1": _claude,
    }
    try:
        validators[protocol](body)
    except ValueError as error:
        logger.warning("agent_request_contract_failed protocol=%s reason=%s", protocol, error)
        raise AgentGatewayError("invalid_agent_request") from None


def _calls(ids):
    pending = set(ids)
    if not all(isinstance(value, str) and value for value in ids) or len(pending) != len(ids):
        raise ValueError("invalid_or_duplicate_call_id")
    return pending


def _consume(pending, identifier):
    if identifier not in pending:
        raise ValueError("orphan_or_duplicate_result")
    pending.remove(identifier)


def _chat(body):
    pending = set()
    for message in body.get("messages", []):
        if message.get("role") == "tool":
            _consume(pending, message.get("tool_call_id"))
            continue
        if pending:
            raise ValueError("interrupted_tool_group")
        pending = _calls([call.get("id") for call in message.get("tool_calls", [])])
    if pending:
        raise ValueError("missing_tool_results")


def _responses(body):
    pending = set()
    for item in body.get("input", []):
        if item.get("type") == "function_call":
            identifier = item.get("call_id")
            if identifier in pending:
                raise ValueError("duplicate_call_id")
            pending.update(_calls([identifier]))
        elif item.get("type") == "function_call_output":
            _consume(pending, item.get("call_id"))
    if pending:
        raise ValueError("missing_tool_results")


def _claude(body):
    pending = set()
    for message in body.get("messages", []):
        content = message.get("content", [])
        blocks = content if isinstance(content, list) else [{"type": "text"}]
        if message.get("role") == "assistant":
            if pending:
                raise ValueError("missing_tool_results")
            pending = _calls(
                [block.get("id") for block in blocks if block.get("type") == "tool_use"]
            )
        else:
            for block in blocks:
                if block.get("type") == "tool_result":
                    _consume(pending, block.get("tool_use_id"))
                elif pending:
                    raise ValueError("interrupted_tool_group")
            if pending:
                raise ValueError("missing_tool_results")
    if pending:
        raise ValueError("missing_tool_results")
