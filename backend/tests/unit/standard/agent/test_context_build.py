from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage


@pytest.mark.parametrize("withdraw_attachment", [False, True])
def test_context_build_revokes_whole_tool_group_without_losing_plan_or_compaction(
    withdraw_attachment,
):
    from short_drama.agent.context.graph import ContextBuild, _eligible_sources

    state = {
        "messages": [
            HumanMessage(content="summary", id="compacted"),
            HumanMessage(
                content="plan", id="task-plan:10", additional_kwargs={"task_context_pinned": True}
            ),
            AIMessage(
                content="",
                id="read",
                additional_kwargs={"subject_keys": ["attachment:10"]}
                if withdraw_attachment
                else {},
                tool_calls=[{"id": "call", "name": "read_image", "args": {}}],
            ),
            ToolMessage(
                content="private image",
                id="image",
                tool_call_id="call",
                additional_kwargs={} if withdraw_attachment else {"source_message_ids": ["31"]},
            ),
        ]
    }
    build = ContextBuild(
        session=None,
        context=None,
        conversation=None,
        task=SimpleNamespace(id=10),
        task_view=None,
        run=None,
        scope=SimpleNamespace(id=20),
        state=state,
        update={},
        restricted={31},
        scope_keys=set(),
    )
    update = _eligible_sources(build)
    assert [item.id for item in update["messages"] if isinstance(item, RemoveMessage)] == [
        "image",
        "read",
    ]
    assert [item.id for item in state["messages"]] == ["compacted", "task-plan:10", "read", "image"]


def test_context_keeps_canonical_goal_last_for_official_selector_and_real_tool_history():
    import asyncio

    from langchain.agents.middleware import LLMToolSelectorMiddleware
    from langchain.agents.middleware.types import ModelRequest, ModelResponse
    from langchain_core.tools import StructuredTool

    from short_drama.agent.runtime.middleware import ContextMiddleware

    reasoning = "original model reasoning " * 40
    call = AIMessage(
        content="",
        id="real-ai",
        additional_kwargs={"reasoning_content": reasoning},
        tool_calls=[{"id": "plan-call", "name": "update_plan", "args": {}}],
    )
    result = ToolMessage(content="saved", id="real-result", tool_call_id="plan-call")
    notes = AIMessage(
        content="working notes",
        id="task-notes:1",
        additional_kwargs={"task_context_pinned": True, "task_context_kind": "working_notes"},
    )
    goal = HumanMessage(
        content="Full original goal with latest correction",
        id="task-sources:1:2",
        additional_kwargs={
            "task_context_pinned": True,
            "source_message_ids": ["original", "correction"],
        },
    )
    plan = HumanMessage(
        content='{"task_plan":{"revision":"2","steps":[]}}',
        id="task-plan:1",
        additional_kwargs={"task_context_pinned": True, "task_context_kind": "plan"},
    )
    messages = [call, result, notes, goal, plan]
    tool = StructuredTool.from_function(lambda: "ok", name="lookup", description="Look up")
    request = ModelRequest(model=SimpleNamespace(), messages=messages, tools=[tool])

    async def handler(actual):
        assert actual.messages == [call, result, notes, plan, goal]
        selected = LLMToolSelectorMiddleware()._prepare_selection_request(actual)
        assert selected.last_user_message is goal
        assert call.additional_kwargs["reasoning_content"] == reasoning
        assert goal.additional_kwargs["source_message_ids"] == ["original", "correction"]
        return ModelResponse(result=[AIMessage(content="done")])

    asyncio.run(ContextMiddleware().awrap_model_call(request, handler))
    assert messages == [call, result, notes, goal, plan]
