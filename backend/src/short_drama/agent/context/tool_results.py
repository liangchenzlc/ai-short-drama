"""Small graph projections backed by the original durable tool receipt."""

import hashlib
import json
from dataclasses import replace

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command

from short_drama.agent.context.budget import estimate_input_tokens, input_limit
from short_drama.agent.context.capabilities import budget_output_reserve, context_profile
from short_drama.agent.context.subjects import eligible_snapshot, subject_memory_keys
from short_drama.agent.tools.contracts import WAIT_GENERATION_TOOL
from short_drama.service.assistant.context.subject import selection_metadata
from short_drama.utils.json_digest import digest

SKILL_BODY_TOOLS = frozenset({"runtime__load_skill", "runtime__read_skill_resource"})
INLINE_TOOLS = SKILL_BODY_TOOLS | {
    "runtime__read_operation_receipt",
    "runtime__ask_user",
    WAIT_GENERATION_TOOL,
}
PROTECTED_MICRO_COMPACT_TOOLS = frozenset(
    {
        "runtime__load_skill",
        "runtime__ask_user",
        WAIT_GENERATION_TOOL,
    }
)
PRUNE_PROTECT_TOKENS = 40_000
PRUNE_MINIMUM_TOKENS = 20_000


def eligible_scope_keys(session, owner_id, snapshot, restricted):
    subjects = eligible_snapshot(snapshot, restricted)
    available = {
        item["subject_key"]
        for item in selection_metadata(session, owner_id, subjects)
        if item["availability"] != "unavailable"
    }
    return subject_memory_keys(
        {
            "subjects": [
                item
                for item in (subjects or {}).get("subjects", [])
                if item["subject_key"] in available
            ]
        }
    )


def source_context_eligible(context, scope_keys, state=None):
    return bool(
        context is not None
        and set(context["subject_keys"]).issubset(scope_keys)
        and (
            state is None
            or set(context["skill_activation_ids"]).issubset(
                item["id"] for item in state.get("skill_activations", []) if item.get("active")
            )
        )
    )


def result_text(content):
    return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)


def public_tool_content(content, tool_name):
    if tool_name != "workbench__read_standard_workspace":
        return content
    result = json.loads(content) if isinstance(content, str) else content
    return json.dumps(
        {key: value for key, value in result.items() if key != "scope_subjects"}, ensure_ascii=False
    )


def result_evidence(content):
    try:
        result = json.loads(content)
    except (ValueError, TypeError):
        result = content
    if isinstance(result, dict):
        if result.get("error"):
            return None
        # 回执和水合身份每次不同，本身不代表读取了新证据。
        result = {
            key: value
            for key, value in result.items()
            if key not in {"receipt_operation_id", "hydration_intent", "hydration_intents"}
        }
    return digest(result)


def result_page(content, character_offset, character_limit):
    text = result_text(content)
    end = min(len(text), character_offset + character_limit)
    return {
        "content": text[character_offset:end],
        "total_characters": len(text),
        "checksum_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "next_offset": end if end < len(text) else None,
    }


def project_tool_result(output, *, operation_id, tool_name, snapshot, wait_state):
    if tool_name == "workbench__read_standard_workspace":
        if isinstance(output, Command):
            output = replace(
                output,
                update={
                    **output.update,
                    "messages": [
                        item.model_copy(
                            update={"content": public_tool_content(item.content, tool_name)}
                        )
                        if isinstance(item, ToolMessage) and item.status != "error"
                        else item
                        for item in output.update["messages"]
                    ],
                },
            )
        elif output.status != "error":
            output = output.model_copy(
                update={"content": public_tool_content(output.content, tool_name)}
            )
    if tool_name in INLINE_TOOLS or wait_state:
        return output
    profile = context_profile(snapshot)
    threshold = min(
        8192,
        input_limit(
            budget_output_reserve(snapshot, "assistant"),
            context_window=profile["context_window_tokens"],
        )
        // 4,
    )
    if isinstance(output, Command):
        return replace(
            output,
            update={
                **output.update,
                "messages": [
                    _project_message(item, operation_id, threshold)
                    if isinstance(item, ToolMessage)
                    else item
                    for item in output.update["messages"]
                ],
            },
        )
    return _project_message(output, operation_id, threshold)


def _project_message(message, operation_id, threshold):
    text = result_text(message.content)
    if message.status == "error" or estimate_input_tokens({"content": text}) <= threshold:
        return message
    try:
        result = json.loads(text)
    except ValueError:
        result = None
    if isinstance(result, dict) and (result.get("hydration_intents") or result.get("error")):
        return message
    page = result_page(text, 0, 1000)
    return message.model_copy(
        update={
            "additional_kwargs": {
                **message.additional_kwargs,
                "tool_result_evidence": result_evidence(message.content),
            },
            "content": json.dumps(
                {
                    "tool_result_offloaded": True,
                    "receipt_operation_id": str(operation_id),
                    "preview": page["content"],
                    "total_characters": page["total_characters"],
                    "checksum_sha256": page["checksum_sha256"],
                    "read_with": {
                        "tool": "runtime__read_operation_receipt",
                        "arguments": {
                            "operation_id": str(operation_id),
                            "view": "result_page",
                            "character_offset": 0,
                            "character_limit": 4000,
                        },
                    },
                },
                ensure_ascii=False,
            ),
        }
    )


def compact_tool_message(message: ToolMessage, *, min_chars: int = 1200) -> ToolMessage | None:
    return _aged_tool_replacement(message, min_chars)


def _aged_tool_replacement(message: ToolMessage, min_chars: int) -> ToolMessage | None:
    if message.status == "error" or message.name in PROTECTED_MICRO_COMPACT_TOOLS:
        return None
    text = result_text(message.content)
    if len(text) <= min_chars:
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict) and (
        parsed.get("tool_result_offloaded")
        or parsed.get("tool_result_compacted")
        or parsed.get("hydration_intents")
    ):
        return None
    receipt_id = parsed.get("receipt_operation_id") if isinstance(parsed, dict) else None
    if not receipt_id and (message.id or "").startswith("operation-result:"):
        receipt_id = message.id.partition(":")[2]
    payload = {
        "tool_result_compacted": True,
        "tool": message.name,
        "preview": text[:240],
        "total_characters": len(text),
    }
    if isinstance(parsed, dict):
        for key in ("activation_id", "path", "offset", "next_offset", "operation_id", "view"):
            if parsed.get(key) is not None:
                payload[key] = parsed[key]
    if receipt_id:
        payload["receipt_operation_id"] = str(receipt_id)
    return message.model_copy(update={"content": json.dumps(payload, ensure_ascii=False)})


def compact_aged_tool_results(
    messages: list,
    *,
    keep_recent_ai_turns: int = 2,
    min_chars: int = 1200,
    protect_recent_tokens: int = 0,
    min_reclaim_tokens: int = 0,
) -> tuple[list, bool]:
    ai_indices = [index for index, item in enumerate(messages) if isinstance(item, AIMessage)]
    if len(ai_indices) <= keep_recent_ai_turns:
        return list(messages), False
    cutoff = ai_indices[-keep_recent_ai_turns]
    if protect_recent_tokens > 0:
        protected = 0
        for index in range(len(messages) - 1, -1, -1):
            protected += estimate_input_tokens({"content": result_text(messages[index].content)})
            if protected >= protect_recent_tokens:
                cutoff = min(cutoff, index)
                break
        else:
            return list(messages), False
    compacted, changed, reclaimed = [], False, 0
    for index, message in enumerate(messages):
        if index < cutoff and isinstance(message, ToolMessage):
            replaced = _aged_tool_replacement(message, min_chars)
            if replaced is not None:
                before = estimate_input_tokens({"content": result_text(message.content)})
                after = estimate_input_tokens({"content": result_text(replaced.content)})
                reclaimed += max(0, before - after)
                compacted.append(replaced)
                changed = True
                continue
        compacted.append(message)
    if not changed or reclaimed < min_reclaim_tokens:
        return list(messages), False
    return compacted, True
