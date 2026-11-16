from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage


def test_context_build_revokes_whole_tool_group_without_losing_plan_or_compaction():
    from short_drama.agent.context.graph import ContextBuild, _eligible_sources

    state = {
        "messages": [
            HumanMessage(content="summary", id="compacted"),
            AIMessage(
                content="plan", id="task-plan:10", additional_kwargs={"task_context_pinned": True}
            ),
            AIMessage(
                content="", id="read", tool_calls=[{"id": "call", "name": "read_image", "args": {}}]
            ),
            ToolMessage(
                content="private image",
                id="image",
                tool_call_id="call",
                additional_kwargs={"source_message_ids": ["31"]},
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
