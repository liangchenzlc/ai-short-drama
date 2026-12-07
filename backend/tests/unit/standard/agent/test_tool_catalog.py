"""The model and MCP consume the same concrete, uniquely named tool definitions."""

import asyncio
import json
from dataclasses import dataclass, fields
from importlib import import_module

import pytest
from jsonschema import validate

from short_drama.core.identity import ActorContext


def test_catalog_examples_validate_against_their_public_input_schema():
    from short_drama.agent.tools.registry import TOOL_SPECS

    for spec in TOOL_SPECS:
        example = next(
            (
                line.removeprefix("调用示例：")
                for line in spec.description.splitlines()
                if line.startswith("调用示例：")
            ),
            None,
        )
        assert example is not None, spec.name
        arguments = json.loads(example)
        if isinstance(spec.args_schema, dict):
            validate(arguments, spec.args_schema)
        else:
            spec.args_schema.model_validate(arguments)


def test_business_identity_does_not_require_a_browser_session():
    assert {field.name for field in fields(ActorContext)} == {
        "user_id",
        "username",
        "email",
        "verified",
        "request_id",
    }
    identity = import_module("short_drama.core.identity")
    browser = identity.SessionActorContext(
        user_id=1,
        username="creator",
        email="creator@example.test",
        verified=True,
        request_id="browser",
        session_id=3,
        csrf_hash="hash",
    )
    assert isinstance(browser, ActorContext)


def test_catalog_has_one_spec_per_retained_capability_and_explicit_mcp_boundary():
    registry = import_module("short_drama.agent.tools.registry")
    assert hasattr(registry, "TOOL_SPECS"), (
        "The single SPEC catalog has not replaced duplicate tables"
    )
    specs = registry.TOOL_SPECS
    assert len(specs) == 45
    assert len({spec.name for spec in specs}) == len(specs)
    assert {spec.name for spec in specs if spec.expose_mcp} == {
        "workbench__apply_canvas_patch",
        "workbench__submit_generation_batch",
        "workbench__get_generation_status",
        "workbench__read_image_group",
        "workbench__read_image_content",
        "workbench__set_image_group_primary",
        "workbench__list_projects",
        "workbench__read_project",
        "workbench__read_assets",
    }
    forbidden = {"run_id", "scope_id", "user_id", "request_message_id", "request_hash", "runtime"}
    for spec in specs:
        schema = (
            spec.args_schema
            if isinstance(spec.args_schema, dict)
            else spec.args_schema.model_json_schema()
        )
        assert not forbidden.intersection(schema.get("properties", {})), spec.name
        assert not spec.expose_mcp or spec.source == "business"
    with pytest.raises(ValueError, match="重复|Duplicate"):
        registry.build_catalog([specs[0], specs[0]])
    assert registry.get_spec("workbench__read_image_content").modes == frozenset(
        {"standard", "infinite_canvas"}
    )


def test_mcp_directory_reads_cannot_expand_assistant_or_frozen_skill_tool_pool():
    from types import SimpleNamespace

    from short_drama.agent.runtime.context import RuntimeContext
    from short_drama.agent.tools.registry import available_specs, get_spec
    from short_drama.service.skills.packages.skill_package import platform_tool_issues

    external = {
        "workbench__list_projects",
        "workbench__read_project",
        "workbench__read_assets",
        "workbench__read_storyboard",
    }
    for target in (
        None,
        {"project_id": "1", "mode": "standard"},
        {"project_id": "1", "mode": "infinite_canvas"},
    ):
        specs = available_specs(SimpleNamespace(execution_target=target), media_enabled=True)
        assert not external.intersection(spec.name for spec in specs)
        if target is None:
            assert all(spec.source == "runtime" for spec in specs)
    context = RuntimeContext(
        owner_id=1,
        task_id=2,
        run_id=3,
        root_scope_id=3,
        fence=(1, "lease"),
        factory=None,
        settings=None,
        root_tool_lookup=get_spec,
        scopes=None,
        root_tool_names=("runtime__load_skill",),
    )
    for name in external:
        assert context.tool_lookup(name) is None
        assert platform_tool_issues([name], context.tool_lookup)


def test_framework_tool_schema_hides_runtime_injection():
    registry = import_module("short_drama.agent.tools.registry")
    assert hasattr(registry, "get_spec"), "A ToolSpec lookup is required"
    adapter = import_module("short_drama.agent.tools.langchain")
    spec = registry.get_spec("workbench__apply_canvas_patch")
    tool = adapter.create_langchain_tool(spec)
    assert tool.name == spec.name
    assert tool.description == spec.description
    assert "runtime" not in tool.tool_call_schema["properties"]
    assert tool.args_schema == spec.args_schema.model_json_schema()
    assert tool.args_schema["additionalProperties"] is False


@pytest.mark.parametrize("name", ["workbench__apply_canvas_patch", "runtime__ask_user"])
def test_frozen_description_does_not_change_the_catalog_tool(name):
    from langchain_core.tools import BaseTool

    from short_drama.agent.tools.langchain import create_langchain_tool
    from short_drama.agent.tools.registry import get_spec

    spec = get_spec(name)
    tool = create_langchain_tool(spec, description="该Run冻结的工具描述")
    assert tool.description == "该Run冻结的工具描述"
    assert spec.description != tool.description
    if isinstance(spec.handler, BaseTool):
        assert tool is not spec.handler
        assert spec.handler.description == spec.description


def test_actual_tool_node_injects_context_and_call_id(monkeypatch):
    from langchain_core.messages import AIMessage
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    from short_drama.agent.tools import langchain as adapter
    from short_drama.agent.tools.registry import get_spec

    observed = []

    @dataclass
    class Context:
        owner_id: int

    context = Context(owner_id=7)

    def invoke(spec, values, context, tool_call_id, state):
        assert state["messages"][-1].tool_calls[0]["id"] == tool_call_id
        observed.append((spec.name, values, context, tool_call_id))
        return {"saved": True}

    monkeypatch.setattr(adapter, "_invoke_business_tool", invoke)
    spec = get_spec("workbench__apply_canvas_patch")
    tool = adapter.create_langchain_tool(spec)
    builder = StateGraph(MessagesState, context_schema=Context)
    builder.add_node("tools", ToolNode([tool], handle_tool_errors=False))
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    graph = builder.compile()
    arguments = {
        "project_id": "4",
        "canvas_id": "canvas-key",
        "patch": {
            "expected_revision": "1",
            "actions": [
                {
                    "action": "create_node",
                    "key": "hero",
                    "values": {"title": "主角", "type": "text"},
                }
            ],
        },
    }
    result = asyncio.run(
        graph.ainvoke(
            {
                "messages": [
                    AIMessage(
                        content="",
                        tool_calls=[
                            {"name": spec.name, "args": arguments, "id": "provider-call-7"}
                        ],
                    )
                ]
            },
            context=context,
        )
    )
    assert observed, result["messages"][-1].content
    assert observed[0][0] == spec.name
    assert observed[0][1].project_id == 4
    assert observed[0][2] is context
    assert observed[0][3] == "provider-call-7"
    assert '"saved": true' in result["messages"][-1].content


def test_runtime_specs_bind_concrete_tools_and_skill_validation_uses_injected_catalog():
    from deepagents.middleware.subagents import SubAgentMiddleware, TaskToolSchema
    from langchain_core.tools import BaseTool

    from short_drama.agent.tools.registry import TOOL_SPECS, get_spec
    from short_drama.service.skills.packages.skill_package import (
        mode_tool_issues,
        platform_tool_issues,
    )

    runtime = [spec for spec in TOOL_SPECS if spec.source == "runtime"]
    assert len(runtime) == 30
    from short_drama.agent.sandbox.native import FILESYSTEM

    native = {tool.name: tool for tool in FILESYSTEM.tools}
    resources = {
        "runtime__import_resources",
        "runtime__export_artifacts",
        "runtime__materialize_skill_resource",
    }
    for spec in runtime:
        if spec.name == "task":
            assert spec.handler is SubAgentMiddleware and spec.args_schema is TaskToolSchema
            assert not spec.expose_mcp and spec.effect == "delegate"
            continue
        assert spec.description
        schema = (
            spec.args_schema
            if isinstance(spec.args_schema, dict)
            else (spec.args_schema.model_json_schema())
        )
        if spec.name in native:
            assert spec.handler is native[spec.name]
        elif (
            spec.name
            in {"runtime__ask_user", "runtime__wait_generation", "runtime__enable_tools"}
            | resources
        ):
            assert isinstance(spec.handler, BaseTool)
            assert spec.name == spec.handler.name
            assert spec.handler.args_schema == spec.args_schema.model_json_schema()
        else:
            assert callable(spec.handler) and not isinstance(spec.handler, BaseTool)
        assert "runtime" not in schema.get("properties", {})
    assert not platform_tool_issues(["workbench__apply_canvas_patch"], get_spec)
    assert platform_tool_issues(["confirm_requirements"], get_spec)
    assert platform_tool_issues(["task"], lambda _name: None)
    assert mode_tool_issues(["workbench__apply_canvas_patch"], ["standard"], get_spec)


@pytest.mark.parametrize("source", ["business", "runtime"])
def test_actual_tool_node_uses_one_strict_input_model_with_defaults_and_aliases(
    monkeypatch, source
):
    from langchain_core.messages import AIMessage
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode
    from pydantic import Field

    from short_drama.agent.tools import langchain as business_adapter
    from short_drama.agent.tools import runtime as runtime_adapter
    from short_drama.agent.tools.contracts import ToolSpec
    from short_drama.core.exceptions import WorkflowError
    from short_drama.schemas.base import InputModel

    class Values(InputModel):
        target_id: int = Field(alias="target")
        limit: int = 7

    observed = []
    context = {"scope": "trusted"}

    def capture(values, context, call_id):
        observed.append((values, context, call_id))
        return {"limit": values.limit}

    if source == "business":
        monkeypatch.setattr(
            business_adapter,
            "_invoke_business_tool",
            lambda spec, values, context, call_id, _state: capture(values, context, call_id),
        )
        spec = ToolSpec("probe", "公开参数契约", Values, lambda *args: None)
        tool = business_adapter.create_langchain_tool(spec)
    else:

        def capture_runtime(handler, execution):
            assert execution.state is None
            return capture(execution.values, execution.context, execution.tool_call_id)

        monkeypatch.setattr(runtime_adapter, "execute_tool", capture_runtime)
        spec = runtime_adapter.runtime_spec("probe", "公开参数契约", Values, lambda *args: None)
        tool = business_adapter.create_langchain_tool(spec)
    builder = StateGraph(MessagesState, context_schema=dict)
    builder.add_node("tools", ToolNode([tool], handle_tool_errors=False))
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    graph = builder.compile()

    async def invoke(arguments, call_id):
        return await graph.ainvoke(
            {
                "messages": [
                    AIMessage(
                        content="", tool_calls=[{"name": "probe", "args": arguments, "id": call_id}]
                    )
                ]
            },
            context=context,
        )

    asyncio.run(invoke({"target": "9"}, "alias-default"))
    assert isinstance(observed[0][0], Values)
    assert observed[0][0].target_id == 9 and observed[0][0].limit == 7
    assert observed[0][1] is context and observed[0][2] == "alias-default"
    with pytest.raises(WorkflowError) as error:
        asyncio.run(invoke({"target": "9", "owner_id": 99}, "untrusted-owner"))
    assert error.value.code == "invalid_tool_arguments"
    assert len(error.value.details["fields"]) == 1
    assert error.value.details["fields"][0]["path"] == "owner_id"
    assert error.value.details["fields"][0]["reason"] == "extra_forbidden"
    assert error.value.details["fields"][0]["message"]
    assert len(observed) == 1


def test_readonly_workbench_keeps_analysis_and_account_memory():
    from types import SimpleNamespace

    from short_drama.agent.tools.contracts import STANDARD_WRITE_TOOLS
    from short_drama.agent.tools.registry import available_specs

    task = SimpleNamespace(execution_target={"mode": "standard"})
    names = {
        spec.name
        for spec in available_specs(
            task, media_enabled=True, workbench_enabled=False, memory_enabled=True
        )
    }
    assert "runtime__describe_creation_target" in names
    assert "runtime__read_conversation_history" in names
    assert "runtime__read_selected_subjects" in names
    assert "workbench__read_current_script" not in names
    assert "runtime__manage_memory" in names
    assert not STANDARD_WRITE_TOOLS.intersection(names)
    assert "runtime__propose_script_patch" not in names
    assert "workbench__submit_generation_batch" not in names


def test_disabled_memory_does_not_remove_conversation_history():
    from types import SimpleNamespace

    from short_drama.agent.tools.registry import available_specs

    task = SimpleNamespace(execution_target={"mode": "standard"})
    names = {spec.name for spec in available_specs(task, media_enabled=True, memory_enabled=False)}
    assert "runtime__read_conversation_history" in names
    assert "runtime__read_memory" not in names
    assert "runtime__manage_memory" not in names


def test_projectless_policy_uses_runtime_transaction_without_business_invocation(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from short_drama.agent.tools import runtime
    from short_drama.agent.tools.langchain import create_langchain_tool
    from short_drama.agent.tools.media_generation import get_generation_policy

    spec = get_generation_policy.SPEC
    assert callable(spec.handler)
    context = SimpleNamespace(
        factory=SimpleNamespace(begin=lambda: nullcontext(object())),
        locked_session=lambda: nullcontext(object()),
        settings=None,
        fence=(1, "lease"),
    )
    monkeypatch.setattr(
        runtime,
        "execution_locked",
        lambda *_: (
            SimpleNamespace(owner_user_id=7),
            SimpleNamespace(execution_target=None),
            None,
            None,
        ),
    )
    monkeypatch.setattr(
        get_generation_policy,
        "generation_policy_locked",
        lambda _session, owner, *, execution_target: SimpleNamespace(
            model_dump=lambda **_: {"owner": owner}
        ),
    )
    tool = create_langchain_tool(spec)
    result = asyncio.run(
        tool.coroutine(runtime=SimpleNamespace(context=context, tool_call_id="policy"))
    )
    assert result == {"owner": 7}


def test_runtime_prepare_fence_skill_merge_receipt_and_command_share_one_path(monkeypatch):
    from contextlib import nullcontext
    from copy import deepcopy
    from types import SimpleNamespace

    from langgraph.types import Command

    from short_drama.agent.core.access import LeaseLost
    from short_drama.agent.tools import runtime
    from short_drama.agent.tools.langchain import create_langchain_tool
    from short_drama.schemas.base import InputModel

    class Values(InputModel):
        pass

    activation = {"id": "skill", "active": False, "source_message_id": "source"}
    operation = SimpleNamespace(tool_call_id=3, result=None)
    order = []
    session = SimpleNamespace(
        get=lambda *_: SimpleNamespace(turn_id=4),
        scalars=lambda *_: SimpleNamespace(all=lambda: [{"activation_updates": [activation]}]),
    )
    context = SimpleNamespace(
        factory=SimpleNamespace(begin=lambda: nullcontext(session)),
        locked_session=lambda: nullcontext(session),
        settings=None,
        scope_id=2,
        run_id=1,
        fence=(1, "lease"),
        tool_lookup=lambda _: None,
    )

    def lock(*_):
        order.append("lock")
        return None, None, None, operation

    def prepare(values, received_context, call_id, *, state):
        assert received_context is context and call_id == "call"
        assert state["scope_id"] == "2"
        order.append("prepare")
        return {"fence": context.fence, "body": "resource"}

    def handler(_session, _conversation, _task, _operation, values, settings, **kwargs):
        order.append("handler")
        assert kwargs["resource_prepared"]["body"] == "resource"
        assert kwargs["state"]["skill_activations"] == [activation]
        kwargs["state"]["skill_activations"][0] = {**activation, "issue": "released"}
        return {"activation_id": "skill", "body": "resource"}

    monkeypatch.setattr(runtime, "execution_locked", lock)
    spec = runtime.runtime_spec(
        "runtime__probe", "probe", Values, handler, prepare=prepare, skill_state=True
    )
    initial = {"scope_id": "2", "skill_activations": [{**activation, "active": True}]}
    result = asyncio.run(
        create_langchain_tool(spec).coroutine(
            runtime=SimpleNamespace(context=context, state=initial, tool_call_id="call")
        )
    )
    assert isinstance(result, Command)
    assert order == ["prepare", "lock", "handler"]
    assert result.update["skill_activations"] == [{**activation, "issue": "released"}]
    assert result.update["messages"][0].additional_kwargs == {
        "skill_activation_ids": ["skill"],
        "source_message_ids": ["source"],
    }
    assert operation.result["activation_updates"] == [{**activation, "issue": "released"}]
    assert initial["skill_activations"][0]["active"] is True

    with pytest.raises(LeaseLost):
        runtime.execute_tool(
            handler,
            runtime.ToolExecution(
                context, "call", Values(), deepcopy(initial), {"fence": (0, "stale")}
            ),
        )
    assert order == ["prepare", "lock", "handler", "lock"]


def test_child_scope_filters_by_spec_policy_instead_of_tool_name():
    from dataclasses import replace

    from short_drama.agent.runtime.context import RuntimeContext, execution_scope
    from short_drama.agent.tools.registry import get_spec

    allowed = replace(get_spec("runtime__read_memory"), name="allowed_probe", child_allowed=True)
    excluded = replace(get_spec("runtime__load_skill"), name="excluded_probe", child_allowed=False)
    specs = {spec.name: spec for spec in (allowed, excluded)}
    context = RuntimeContext(
        owner_id=1,
        task_id=2,
        run_id=3,
        root_scope_id=4,
        fence=(1, "lease"),
        factory=None,
        settings=None,
        root_tool_lookup=specs.__getitem__,
        scopes=None,
        root_tool_names=tuple(specs),
    )
    assert context.permitted_tool_names == ("allowed_probe", "excluded_probe")
    token = execution_scope.set(5)
    try:
        assert context.permitted_tool_names == ("allowed_probe",)
        assert context.tool_lookup("excluded_probe") is None
        assert context.tool_lookup("allowed_probe") is allowed
    finally:
        execution_scope.reset(token)


def test_visibility_keeps_mode_defaults_and_preserves_system_message():
    import asyncio
    from types import SimpleNamespace

    from langchain.agents.middleware.types import ModelRequest, ModelResponse
    from langchain_core.messages import AIMessage, SystemMessage

    from short_drama.agent.runtime.agent import assistant_middleware
    from short_drama.agent.runtime.tool_visibility import ToolVisibilityMiddleware
    from short_drama.agent.tools.langchain import create_langchain_tool
    from short_drama.agent.tools.registry import TOOL_SPECS
    from tests.support.assistant_model import ScriptedModel

    tools = [create_langchain_tool(spec) for spec in TOOL_SPECS]
    system = SystemMessage(content="BASE_SYSTEM")

    for mode, expected in (
        (
            None,
            {
                "runtime__ask_user",
                "runtime__update_plan",
                "runtime__enable_tools",
                "runtime__load_skill",
                "runtime__read_skill_resource",
                "task",
            },
        ),
        (
            "standard",
            {
                "runtime__ask_user",
                "runtime__update_plan",
                "runtime__enable_tools",
                "runtime__load_skill",
                "runtime__read_skill_resource",
                "task",
                "runtime__read_selected_subjects",
                "workbench__read_standard_workspace",
                "workbench__edit_standard_writing",
            },
        ),
        (
            "infinite_canvas",
            {
                "runtime__ask_user",
                "runtime__update_plan",
                "runtime__enable_tools",
                "runtime__load_skill",
                "runtime__read_skill_resource",
                "task",
                "runtime__describe_creation_target",
                "runtime__read_selected_subjects",
                "workbench__apply_canvas_patch",
            },
        ),
    ):
        middleware = assistant_middleware(
            model=ScriptedModel(replies=[]),
            tools=tools,
            snapshot={"execution_target": {"mode": mode}} if mode else {},
        )
        visibility = next(item for item in middleware if isinstance(item, ToolVisibilityMiddleware))
        visible = set()
        seen_system = []

        async def capture(request, seen_tools=visible, seen_sys=seen_system):
            seen_tools.update(tool.name for tool in request.tools)
            seen_sys.append(request.system_message)
            return ModelResponse(result=[AIMessage(content="ready")])

        asyncio.run(
            visibility.awrap_model_call(
                ModelRequest(
                    model=SimpleNamespace(),
                    tools=tools,
                    messages=[],
                    system_message=system,
                    state={
                        "execution_mode": mode,
                        "permitted_tool_names": [tool.name for tool in tools],
                    },
                ),
                capture,
            )
        )
        assert visible == expected
        assert seen_system == [system]


def test_generation_wait_uses_the_submit_receipt_generation_ids():
    from pydantic import ValidationError

    from short_drama.agent.tools.media_generation.wait_generation import WaitGenerationRequest

    assert WaitGenerationRequest.model_validate({"generation_ids": ["42"]}).generation_ids == [42]
    with pytest.raises(ValidationError):
        WaitGenerationRequest.model_validate({"task_ids": ["42"]})
