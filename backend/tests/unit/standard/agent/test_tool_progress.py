"""Progress depends on new evidence, not whether any tool happened to succeed."""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.runtime.middleware import _pinned_pairs
from short_drama.agent.runtime.output_recovery import tool_failure_update


def advance(state, index, *, ref="a", content=None, failure=True, extra_read=False):
    identifiers = [f"call-{index}"] + ([f"read-{index}"] if extra_read else [])
    calls = [
        {"id": identifier, "name": "lookup", "args": {"ref_id": ref if position == 0 else "known"}}
        for position, identifier in enumerate(identifiers)
    ]
    state["messages"] = [AIMessage(content="", tool_calls=calls)]
    for position, identifier in enumerate(identifiers):
        failed = failure and position == 0
        result = (
            {"error": {"code": "not_found"}}
            if failed
            else {"content": content or "same evidence", "receipt_operation_id": str(index)}
        )
        state["messages"].append(
            ToolMessage(
                content=json.dumps(result),
                tool_call_id=identifier,
                name="lookup",
                status="error" if failed else "success",
            )
        )
    state.update(tool_failure_update(state))


@pytest.mark.parametrize("vary_arguments", [False, True])
def test_repeated_failures_cannot_evade_guard_by_changing_arguments(vary_arguments):
    state = {}
    for index in range(2):
        advance(state, index, ref=str(index) if vary_arguments else str(index % 2))
    with pytest.raises(AgentGatewayError, match="agent_tool_no_progress"):
        advance(state, 2, ref="different")


def test_repeating_successful_read_with_new_receipt_is_not_progress():
    state = {}
    for index in range(3):
        advance(state, index, failure=False)
    with pytest.raises(AgentGatewayError, match="agent_tool_no_progress"):
        advance(state, 3, failure=False)


def test_successful_noop_beside_failing_tool_does_not_reset_guard():
    state = {}
    for index in range(3):
        advance(state, index, ref=str(index % 2), extra_read=True)
    with pytest.raises(AgentGatewayError, match="agent_tool_no_progress"):
        advance(state, 3, extra_read=True)


def test_new_evidence_keeps_long_tasks_running_and_replay_is_counted_once():
    state = {}
    for index in range(20):
        advance(state, index, content=f"page {index}", failure=False)
        assert tool_failure_update(state)["tool_failure_streak"] == state["tool_failure_streak"]
    advance(state, 20)
    advance(state, 21)
    advance(state, 22, content="corrected source", failure=False)
    advance(state, 23)
    advance(state, 24)


def test_new_media_freeze_identity_and_purpose_are_not_new_evidence():
    state = {}
    for index in range(4):
        state["messages"] = [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": str(index),
                        "name": "runtime__read_resource",
                        "args": {"ref_id": "same-image", "purpose": f"attempt {index}"},
                    }
                ],
            ),
            ToolMessage(
                content=json.dumps(
                    {
                        "resource_ref": {"ref_id": "same-image", "checksum": "a" * 64},
                        "receipt_operation_id": str(index),
                        "hydration_intent": {"invocation_id": str(index)},
                        "hydration_intents": [{"invocation_id": str(index)}],
                    }
                ),
                tool_call_id=str(index),
                name="runtime__read_resource",
            ),
        ]
        if index == 3:
            with pytest.raises(AgentGatewayError, match="agent_tool_no_progress"):
                tool_failure_update(state)
        else:
            state.update(tool_failure_update(state))


def test_offloaded_read_receipt_identity_is_not_new_evidence():
    from short_drama.agent.context.tool_results import _project_message

    state = {}
    for index in range(4):
        message = _project_message(
            ToolMessage(
                content=json.dumps(
                    {"content": "same source " * 6000, "receipt_operation_id": str(index)}
                ),
                name="runtime__read_resource",
                tool_call_id=str(index),
            ),
            operation_id=index,
            threshold=1000,
        )
        assert json.loads(message.content)["tool_result_offloaded"]
        state["messages"] = [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": str(index),
                        "name": "runtime__read_resource",
                        "args": {"ref_id": "same-source"},
                    }
                ],
            ),
            message,
        ]
        if index == 3:
            with pytest.raises(AgentGatewayError, match="agent_tool_no_progress"):
                tool_failure_update(state)
        else:
            state.update(tool_failure_update(state))


@pytest.mark.parametrize("content", ["Error invoking tool: missing name", "[]", '"error"'])
def test_failed_skill_messages_are_not_pinned_as_skill_bodies(content):
    message = ToolMessage(
        content=content,
        name="runtime__load_skill",
        tool_call_id="bad-skill",
        status="error",
    )
    assert _pinned_pairs([message], []) == []
