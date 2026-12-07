"""Project persisted provider envelopes into messages, without rehydrating resources."""

import base64
import json

from openai._streaming import SSEDecoder
from openai.lib.streaming._deltas import accumulate_delta

from short_drama.agent.runtime.trace_content import display_safe


def request_view(envelopes):
    messages, tools, options = [], [], []
    for envelope in envelopes:
        body = envelope.get("body")
        if body is None:
            messages.append(envelope)
            continue
        for key in ("system", "instructions"):
            if key in body:
                messages.append({"role": "system", "content": body[key]})
        items = body.get("messages", body.get("input", []))
        if isinstance(items, str):
            items = [{"role": "user", "content": items}]
        for item in items:
            # Responses API uses typed input items; keep call IDs and block order intact.
            role = {"function_call": "assistant", "function_call_output": "tool"}.get(
                item.get("type"), item.get("role", item.get("type"))
            )
            messages.append({**item, "role": role})
        tools.extend(body.get("tools", []))
        options.append(
            {
                "protocol": envelope.get("protocol"),
                "model_call_id": envelope.get("model_call_id"),
                **{
                    k: v
                    for k, v in body.items()
                    if k not in {"messages", "system", "input", "instructions", "tools"}
                },
            }
        )
    return {"messages": messages, "tools": tools, "settings": options}


def response_view(response):
    if not response:
        return None
    if graph := response.get("graph_message"):
        data = graph["data"]
        return {
            "source": "Agent 消息",
            "value": {
                k: data[k]
                for k in ("content", "tool_calls", "invalid_tool_calls")
                if k in data and (k == "content" or data[k])
            },
        }
    raw = response.get("raw") or {}
    if not raw.get("body_b64"):
        return None
    try:
        body = base64.b64decode(raw["body_b64"], validate=True)
        if raw.get("content_type", "").startswith("text/event-stream"):
            events = [
                e.json()
                for e in SSEDecoder().iter_bytes(iter([body]))
                if e.data and e.data != "[DONE]"
            ]
            # Helper decisions can exist only as fragmented function-call arguments in SSE.
            message = {}
            for event in events:
                for choice in event.get("choices", []):
                    if choice.get("index", 0) == 0:
                        delta = choice.get("delta", {})
                        accumulate_delta(
                            message,
                            {
                                k: delta[k]
                                for k in ("content", "tool_calls", "function_call")
                                if delta.get(k)
                            },
                        )
            value = message or events
        else:
            receipt = json.loads(body)
            if receipt.get("choices"):
                value = receipt["choices"][0].get("message", receipt["choices"][0])
            else:
                value = receipt.get("output", receipt.get("content", receipt))
    except (ValueError, TypeError, RuntimeError):
        return {"source": "供应商回执", "value": "已有回执，但无法解析其内容。"}
    return {"source": "供应商回执", "value": value}


def safe_value(value):
    # Tool messages can contain JSON encoded as text: redact keys before pretty-printing.
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            parsed = json.loads(value)
        except ValueError:
            pass
        else:
            clean = safe_value(parsed)
            return value if clean == parsed else json.dumps(clean, ensure_ascii=False)
    if isinstance(value, dict):
        return {k: safe_value(v) for k, v in value.items() if k in display_safe({k: None})}
    if isinstance(value, list):
        return [safe_value(v) for v in value]
    if isinstance(value, int) and abs(value) > 2**53 - 1:
        return str(value)
    return display_safe(value)
