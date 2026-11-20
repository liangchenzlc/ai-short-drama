"""Tool discovery stays within the graph; users never need an activation interaction."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.runtime.context import AssistantState
from short_drama.agent.runtime.middleware import SkillToolsMiddleware
from short_drama.agent.runtime.output_recovery import tool_failure_update
from short_drama.agent.runtime.tool_visibility import ToolVisibilityMiddleware
from short_drama.agent.tools.context.enable_tools import SPEC
from short_drama.agent.tools.langchain import create_langchain_tool
from tests.support.assistant_model import ScriptedModel


@tool
def first() -> str:
    """用途：Read the first item."""
    return "first item"


@tool
def second() -> str:
    """用途：Read the second item."""
    return "second item"


def test_main_model_enables_parallel_tools_and_uses_them_without_user_input():
    model = ScriptedModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "enable-a", "name": SPEC.name, "args": {"names": ["first"]}},
                    {"id": "enable-b", "name": SPEC.name, "args": {"names": ["second"]}},
                ],
            ),
            AIMessage(content="", tool_calls=[{"id": "read", "name": "first", "args": {}}]),
            AIMessage(content="Complete"),
            AIMessage(content="Restored"),
        ]
    )
    tools = [create_langchain_tool(SPEC), first, second]
    visible = []
    middleware = ToolVisibilityMiddleware(tools)
    original = middleware.awrap_model_call

    async def observe(request, handler):
        async def capture(actual):
            visible.append({tool.name for tool in actual.tools})
            return await handler(actual)

        return await original(request, capture)

    middleware.awrap_model_call = observe
    graph = create_agent(
        model,
        tools=tools,
        state_schema=AssistantState,
        middleware=[middleware],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "visibility"}}
    context = SimpleNamespace(scope_id=1, permitted_tool_names=(SPEC.name, "first", "second"))

    async def exercise():
        result = await graph.ainvoke(
            {
                "messages": [HumanMessage(content="Read both")],
                "scope_id": "1",
                "permitted_tool_names": list(context.permitted_tool_names),
            },
            config=config,
            context=context,
        )
        restored = await graph.ainvoke(
            {"messages": [HumanMessage(content="Continue")]}, config=config, context=context
        )
        return result, restored

    result, restored = asyncio.run(exercise())
    assert result["messages"][-1].content == "Complete"
    assert result["enabled_tool_names"] == ["first", "second"]
    assert restored["enabled_tool_names"] == ["first", "second"]
    assert visible[0] == {SPEC.name}
    assert all(names == {SPEC.name, "first", "second"} for names in visible[1:])
    assert sum(message.type == "human" for message in result["messages"]) == 1


@pytest.mark.parametrize("name", ["unknown", "second"])
def test_unavailable_enablement_is_a_tool_error_the_model_can_correct(name):
    model = ScriptedModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[{"id": "bad", "name": SPEC.name, "args": {"names": ["first", name]}}],
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "good", "name": SPEC.name, "args": {"names": ["first"]}}],
            ),
            AIMessage(content="Complete"),
        ]
    )
    tools = [create_langchain_tool(SPEC), first, second]
    graph = create_agent(
        model,
        tools=tools,
        state_schema=AssistantState,
        middleware=[ToolVisibilityMiddleware(tools)],
    )
    result = asyncio.run(
        graph.ainvoke(
            {
                "messages": [HumanMessage(content="Read")],
                "scope_id": "1",
                "permitted_tool_names": [SPEC.name, "first"],
            },
            context=SimpleNamespace(scope_id=1, permitted_tool_names=(SPEC.name, "first")),
        )
    )
    receipt = next(message for message in result["messages"] if message.type == "tool")
    assert receipt.status == "error"
    assert json.loads(receipt.content)["error"]["code"] == "agent_tools_unavailable"
    assert result["enabled_tool_names"] == ["first"]
    assert result["messages"][-1].content == "Complete"


def test_tool_schemas_are_intersected_with_live_scope_and_skill_dependencies():
    tools = [create_langchain_tool(SPEC), first, second]
    middleware = ToolVisibilityMiddleware(tools)
    request = ModelRequest(
        model=SimpleNamespace(),
        tools=tools,
        messages=[],
        state={
            "permitted_tool_names": [SPEC.name, "first"],
            "enabled_tool_names": ["second"],
            "skill_activations": [{"active": True, "skill": {"required_tools": ["first"]}}],
        },
        runtime=Runtime(context=SimpleNamespace(tool_lookup={"first": first}.get)),
    )

    async def capture(actual):
        assert {tool.name for tool in actual.tools} == {SPEC.name, "first"}
        assert actual.system_message is None
        return ModelResponse(result=[AIMessage(content="Complete")])

    async def include_skill(actual):
        return await SkillToolsMiddleware(tools).awrap_model_call(actual, capture)

    asyncio.run(middleware.awrap_model_call(request, include_skill))


def test_repeated_enablement_uses_existing_no_progress_guard():
    class Progress(AgentMiddleware):
        async def abefore_model(self, state, runtime):
            return tool_failure_update(state)

    model = ScriptedModel(
        replies=[
            *[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": f"enable-{index}",
                            "name": SPEC.name,
                            "args": {"names": ["first"]},
                        }
                    ],
                )
                for index in range(4)
            ],
            AIMessage(content="Should not be reached"),
        ]
    )
    tools = [create_langchain_tool(SPEC), first]
    graph = create_agent(
        model,
        tools=tools,
        state_schema=AssistantState,
        middleware=[Progress(), ToolVisibilityMiddleware(tools)],
    )
    names = (SPEC.name, "first")
    with pytest.raises(AgentGatewayError, match="agent_tool_no_progress"):
        asyncio.run(
            graph.ainvoke(
                {
                    "messages": [HumanMessage(content="Read")],
                    "scope_id": "1",
                    "permitted_tool_names": list(names),
                },
                context=SimpleNamespace(scope_id=1, permitted_tool_names=names),
            )
        )
    assert len(model.requests) == 4
