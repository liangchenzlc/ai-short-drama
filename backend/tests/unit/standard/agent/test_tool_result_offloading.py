import hashlib
import json
from copy import deepcopy

import pytest
from langchain_core.messages import ToolMessage, message_to_dict
from langgraph.types import Command
from pydantic import ValidationError

from short_drama.agent.context import tool_results
from short_drama.schemas.assistant.operations.tool_inputs import ReadReceipt


def test_large_result_is_recoverable_without_mutating_saved_message_or_command():
    message = ToolMessage(
        content=json.dumps({"content": "原始正文。" * 10000}, ensure_ascii=False),
        name="execute",
        id="result-message",
        tool_call_id="call-1",
        additional_kwargs={"source_message_ids": ["12"], "subject_keys": ["subject:1"]},
    )
    saved = deepcopy(message_to_dict(message))
    output = Command(update={"messages": [message], "files": {"/draft.md": "saved"}}, goto="next")

    projected = tool_results.project_tool_result(
        output, operation_id=10, tool_name="execute", snapshot={}, wait_state=None
    )

    visible = projected.update["messages"][0]
    result = json.loads(visible.content)
    assert message_to_dict(message) == saved
    assert visible.id == message.id
    assert visible.tool_call_id == message.tool_call_id
    assert visible.additional_kwargs == {
        **message.additional_kwargs,
        "tool_result_evidence": tool_results.result_evidence(message.content),
    }
    assert projected.update["files"] == output.update["files"]
    assert projected.goto == output.goto
    assert len(visible.content) < 3000
    assert result["receipt_operation_id"] == "10"
    assert result["checksum_sha256"] == hashlib.sha256(message.content.encode()).hexdigest()
    assert result["read_with"]["arguments"] == {
        "operation_id": "10",
        "view": "result_page",
        "character_offset": 0,
        "character_limit": 4000,
    }


@pytest.mark.parametrize(
    ("tool_name", "content", "wait_state"),
    [
        ("runtime__load_skill", {"instructions": "方法正文" * 20000}, None),
        ("runtime__read_skill_resource", {"content": "资料正文" * 20000}, None),
        ("workbench__read_image_content", {"hydration_intents": [{"data": "x" * 40000}]}, None),
        ("runtime__ask_user", {"answer": "用户回答" * 20000}, {"kind": "user_input"}),
        ("runtime__wait_generation", {"content": "生成状态" * 20000}, {"kind": "generation"}),
        ("execute", {"error": {"message": "错误详情" * 20000}}, None),
    ],
)
def test_active_protocol_results_are_kept(tool_name, content, wait_state):
    message = ToolMessage(content=json.dumps(content), tool_call_id="call", name=tool_name)
    assert (
        tool_results.project_tool_result(
            message, operation_id=10, tool_name=tool_name, snapshot={}, wait_state=wait_state
        )
        is message
    )


def test_result_pages_reassemble_original_body_with_one_checksum():
    content = json.dumps({"content": "完整内容\n" * 3000}, ensure_ascii=False)
    pages, offset = [], 0
    while offset is not None:
        page = tool_results.result_page(content, offset, 4000)
        pages.append(page)
        offset = page["next_offset"]
    assert "".join(page["content"] for page in pages) == content
    assert {page["total_characters"] for page in pages} == {len(content)}
    assert {page["checksum_sha256"] for page in pages} == {
        hashlib.sha256(content.encode()).hexdigest()
    }


def test_offload_threshold_tracks_declared_remaining_input_capacity():
    message = ToolMessage(content="x" * 7000, tool_call_id="call", name="execute")
    snapshot = {
        "capability_cache": {
            "agent_inputs": {"context_window_tokens": 16384, "max_output_tokens": 8192}
        }
    }
    assert (
        tool_results.project_tool_result(
            message, operation_id=10, tool_name="execute", snapshot={}, wait_state=None
        )
        is message
    )
    projected = tool_results.project_tool_result(
        message, operation_id=10, tool_name="execute", snapshot=snapshot, wait_state=None
    )
    assert json.loads(projected.content)["tool_result_offloaded"]


def test_receipt_page_input_bounds():
    values = ReadReceipt(operation_id="10", view="result_page")
    assert values.character_offset == 0
    assert values.character_limit == 4000
    with pytest.raises(ValidationError):
        ReadReceipt(operation_id="10", character_limit=6001)


@pytest.mark.parametrize(
    "change",
    [
        {"subject_keys": ["other"]},
        {"skill_activation_ids": ["released"]},
    ],
)
def test_result_source_eligibility_rejects_revoked_context(change):
    context = {
        "subject_keys": ["subject"],
        "skill_activation_ids": ["active"],
    }
    state = {"skill_activations": [{"id": "active", "active": True}]}
    assert tool_results.source_context_eligible(context, {"subject"}, state)
    assert not tool_results.source_context_eligible({**context, **change}, {"subject"}, state)


def test_compact_aged_tool_results_folds_only_old_large_non_inline_results():
    from langchain_core.messages import AIMessage

    old_large = ToolMessage(
        content=json.dumps(
            {"receipt_operation_id": "77", "text": "旧正文" * 600}, ensure_ascii=False
        ),
        name="read_file",
        id="operation-result:77",
        tool_call_id="c1",
    )
    old_skill = ToolMessage(
        content=json.dumps({"instructions": "方法正文" * 600}, ensure_ascii=False),
        name="runtime__load_skill",
        id="operation-result:78",
        tool_call_id="c2",
    )
    recent_large = ToolMessage(
        content=json.dumps({"text": "新正文" * 600}, ensure_ascii=False),
        name="read_file",
        id="operation-result:99",
        tool_call_id="c5",
    )
    messages = [
        AIMessage(content="", id="a1"),
        old_large,
        old_skill,
        AIMessage(content="", id="a2"),
        AIMessage(content="", id="a3"),
        AIMessage(content="", id="a4"),
        AIMessage(content="", id="a5"),
        recent_large,
    ]
    compacted, changed = tool_results.compact_aged_tool_results(messages, keep_recent_ai_turns=4)
    assert changed is True
    folded = json.loads(compacted[1].content)
    assert folded["tool_result_compacted"] is True
    assert folded["receipt_operation_id"] == "77"
    assert len(compacted[1].content) < 500
    assert compacted[2].content == old_skill.content
    assert compacted[-1].content == recent_large.content
    # 再次执行幂等
    _, changed_again = tool_results.compact_aged_tool_results(compacted, keep_recent_ai_turns=4)
    assert changed_again is False


def test_compact_aged_tool_results_folds_old_skill_resource_and_respects_prune_guards():
    from langchain_core.messages import AIMessage

    old_doc = ToolMessage(
        content=json.dumps(
            {
                "activation_id": "10",
                "path": "references/01-locks.md",
                "offset": 0,
                "next_offset": None,
                "content": "参考资料正文" * 1200,
            },
            ensure_ascii=False,
        ),
        name="runtime__read_skill_resource",
        id="operation-result:201",
        tool_call_id="r1",
    )
    recent_doc = ToolMessage(
        content=json.dumps(
            {"path": "references/02.md", "content": "新资料" * 500}, ensure_ascii=False
        ),
        name="runtime__read_skill_resource",
        id="operation-result:202",
        tool_call_id="r2",
    )
    messages = [
        AIMessage(content="", id="a1"),
        old_doc,
        AIMessage(content="", id="a2"),
        recent_doc,
        AIMessage(content="", id="a3"),
    ]
    # min_reclaim_tokens guard skips tiny savings (protects prompt cache)
    unchanged, changed = tool_results.compact_aged_tool_results(
        messages, keep_recent_ai_turns=2, min_reclaim_tokens=50_000
    )
    assert changed is False and unchanged[1].content == old_doc.content

    # When reclaim clears threshold, aged read_skill_resource folds while preserving path metadata
    compacted, changed = tool_results.compact_aged_tool_results(
        messages, keep_recent_ai_turns=2, min_reclaim_tokens=1_000
    )
    assert changed is True
    folded = json.loads(compacted[1].content)
    assert folded["tool_result_compacted"] is True
    assert folded["path"] == "references/01-locks.md"
    assert folded["activation_id"] == "10"
    assert compacted[3].content == recent_doc.content
