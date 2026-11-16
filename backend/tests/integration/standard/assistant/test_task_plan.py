"""Task plans use real MySQL transactions, runtime locks and compiled context hooks."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph.message import add_messages
from sqlalchemy import select

from short_drama.agent.context.graph import scope_context
from short_drama.agent.task.state import apply_inputs_locked, read_task
from short_drama.agent.tools.registry import get_spec
from short_drama.agent.tools.runtime import ToolExecution, execute_tool, execution_locked
from short_drama.domain.assistant.conversations.models import AgentConversation, AgentEvent
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall
from short_drama.domain.assistant.tasks.task import AgentTask
from tests.integration.standard.assistant.test_agent_context_compaction import runtime
from tests.integration.standard.assistant.test_execution_scopes import calls_for
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace as harness_workspace,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import new_task, task_service
from tests.support.assistant_model import ScriptedModel

pytestmark = pytest.mark.integration
STEPS = [
    {"title": "读取素材", "status": "in_progress"},
    {"title": "整理分镜", "status": "pending"},
    {"title": "核对结果", "status": "pending"},
]


def plan_execution(workspace):
    from short_drama.service.assistant.execution.tools import AgentToolExecutionService

    conversation, accepted = new_task(workspace)
    _saver, context = runtime(workspace, accepted)
    ids = calls_for(context.factory, accepted, context.scope_id, tool_name="runtime__update_plan")
    with context.factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        current = session.get(AgentConversation, conversation.id)
        apply_inputs_locked(session, current, task, session.get(AgentRun, accepted.run.id))
        call = session.get(AgentToolCall, ids[0])
        call.arguments = {"parsed": {"steps": STEPS}}
        call_id = call.provider_call_id
    operation_id, _ = AgentToolExecutionService(context).start_tool(
        {"id": call_id, "name": "runtime__update_plan", "args": {"steps": STEPS}},
        {"permitted_tool_names": ["runtime__update_plan"], "applied_input_revision": 1},
    )
    return conversation, accepted, context, call_id, operation_id


def test_plan_write_noop_and_rollback_share_one_event_transaction(harness_workspace):
    from short_drama.service.assistant.execution.tools import AgentToolExecutionService

    conversation, accepted, context, call_id, operation_id = plan_execution(harness_workspace)
    spec = get_spec("runtime__update_plan")
    values = spec.args_schema(steps=STEPS)
    with context.factory() as session:
        task = session.get(AgentTask, accepted.task.id)
        revision, version, updated_at = task.plan_revision, task.row_version, task.updated_at
        item_seq = session.get(AgentConversation, conversation.id).next_item_seq
    result = execute_tool(spec.handler, ToolExecution(context, call_id, values))
    assert result == {"updated": True, "plan_revision": "2", "steps": STEPS}
    with context.factory() as session:
        task = session.get(AgentTask, accepted.task.id)
        assert (task.plan_revision, task.row_version) == (revision + 1, version + 1)
        assert task.updated_at > updated_at
        assert task.plan == {"steps": STEPS}
        assert read_task(session, task).model_dump(mode="json")["plan"] == {
            "revision": "2",
            "steps": STEPS,
        }
        assert session.get(AgentConversation, conversation.id).next_item_seq == item_seq
        events = session.scalars(
            select(AgentEvent).where(AgentEvent.event_type == "plan.updated")
        ).all()
        assert len(events) == 1
        assert events[0].payload == {
            "task_id": str(task.id),
            "state_version": str(version + 1),
            "plan_revision": "2",
            "steps": STEPS,
        }
        version, updated_at = task.row_version, task.updated_at
    assert execute_tool(spec.handler, ToolExecution(context, call_id, values)) == {
        "updated": False,
        "plan_revision": "2",
        "steps": STEPS,
    }
    with pytest.raises(RuntimeError, match="rollback"):
        with context.factory.begin() as session:
            current, task, _run, operation = execution_locked(session, context, call_id)
            changed = spec.args_schema(steps=[{"title": "新步骤", "status": "done"}])
            spec.handler(session, current, task, operation, changed, context.settings)
            session.flush()
            raise RuntimeError("rollback")
    with context.factory() as session:
        task = session.get(AgentTask, accepted.task.id)
        assert (task.plan_revision, task.row_version, task.updated_at) == (2, version, updated_at)
        assert task.plan == {"steps": STEPS}
        assert (
            len(
                session.scalars(
                    select(AgentEvent).where(AgentEvent.event_type == "plan.updated")
                ).all()
            )
            == 1
        )
    AgentToolExecutionService(context).finish_tool(
        operation_id, ToolMessage(content=json.dumps(result), tool_call_id=call_id)
    )
    with context.factory() as session:
        manager = task_service(session, context.settings)
        state = manager.task_runtime_state(conversation.id)
        assert all(
            block.trace_visibility == "hidden"
            for block in state.trace_blocks
            if block.tool_name == spec.name
        )
        operation = next(
            item
            for item in manager.operation_page(accepted.task.id).items
            if item.id == operation_id
        )
        assert operation.trace_visibility == "hidden"


def test_task_plan_starts_as_explicit_empty_snapshot(harness_workspace):
    _conversation, accepted = new_task(harness_workspace)
    assert accepted.task.model_dump(mode="json")["plan"] == {"revision": "1", "steps": []}
    factory, _settings, _model = harness_workspace
    with factory() as session:
        assert session.get(AgentTask, accepted.task.id).plan == {"steps": []}


def test_root_plan_replaces_fixed_message_and_survives_framework_compaction(harness_workspace):
    from short_drama.agent.runtime.agent import build_agent
    from short_drama.agent.runtime.middleware import ContextMiddleware, SkillSummarizationMiddleware

    _conversation, accepted = new_task(harness_workspace)
    saver, context = runtime(harness_workspace, accepted)
    with context.factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        task.plan, task.plan_revision = {"steps": STEPS}, 2
    state = {"messages": []}
    first = scope_context(context, state, "")
    state.update(first, messages=add_messages([], first["messages"]))
    changed = [{"title": "核对结果", "status": "done"}]
    with context.factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        task.plan, task.plan_revision = {"steps": changed}, 3
    second = scope_context(context, state, "")
    merged = add_messages(state["messages"], second["messages"])
    plans = [message for message in merged if message.id == f"task-plan:{accepted.task.id}"]
    assert len(plans) == 1
    assert isinstance(plans[0], HumanMessage)
    assert plans[0].additional_kwargs == {"task_context_pinned": True, "task_context_kind": "plan"}
    assert json.loads(plans[0].content) == {"task_plan": {"revision": "3", "steps": changed}}
    main = ScriptedModel(replies=[AIMessage(content="第一次"), AIMessage(content="第二次")])
    summary = ScriptedModel(
        replies=[AIMessage(content="原始内容摘要"), AIMessage(content="补充摘要")]
    )
    graph = build_agent(
        model=main,
        tools=[],
        middleware=[
            ContextMiddleware(),
            SkillSummarizationMiddleware(
                model=summary, trigger=("messages", 4), keep=("messages", 2)
            ),
        ],
        checkpointer=saver,
        system_prompt="执行计划",
    )
    config = {"configurable": {"thread_id": saver.thread_id}}

    async def invoke():
        for _ in range(2):
            result = await graph.ainvoke(
                {"messages": [HumanMessage(content=f"背景{i}") for i in range(8)]},
                config,
                context=context,
            )
            assert sum(message.id == plans[0].id for message in result["messages"]) == 1
            plan = next(message for message in main.requests[-1] if message.id == plans[0].id)
            assert json.loads(plan.content)["task_plan"] == {"revision": "3", "steps": changed}
            assert isinstance(plan, HumanMessage)
            assert main.requests[-1][-1].id.startswith("task-sources:")

    asyncio.run(invoke())
    assert len(summary.requests) == 2


def test_empty_plan_and_child_scope_do_not_receive_root_plan(harness_workspace):
    from short_drama.agent.runtime.context import execution_scope

    _conversation, accepted = new_task(harness_workspace)
    _saver, context = runtime(harness_workspace, accepted)
    assert all(
        message.additional_kwargs.get("task_context_kind") != "plan"
        for message in scope_context(context, {"messages": []}, "")["messages"]
    )
    identifiers = calls_for(context.factory, accepted, context.scope_id)
    with context.factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        task.plan = {"steps": STEPS}
    child = context.scopes.child(context.scope_id, identifiers[0])
    token = execution_scope.set(child.id)
    try:
        update = scope_context(context, {"messages": []}, "child:1")
        assert all(
            message.additional_kwargs.get("task_context_kind") != "plan"
            for message in update["messages"]
        )
        assert "runtime__update_plan" not in update["permitted_tool_names"]
    finally:
        execution_scope.reset(token)


def test_fresh_run_restores_task_plan_after_input_revision_advances(harness_workspace):
    _conversation, accepted = new_task(harness_workspace)
    conversation_id = accepted.task.conversation_id
    factory, settings, _model = harness_workspace
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, conversation_id)
        apply_inputs_locked(session, conversation, task, session.get(AgentRun, accepted.run.id))
        spec = get_spec("runtime__update_plan")
        spec.handler(
            session,
            conversation,
            task,
            SimpleNamespace(run_id=accepted.run.id),
            spec.args_schema(steps=STEPS),
            settings,
        )
    with factory() as session:
        manager = task_service(session, settings)
        manager.control_task(accepted.task.id, {"kind": "stop"}, "stop-with-plan")
        resumed = manager.send_task_message(
            conversation_id,
            {"task_id": accepted.task.id, "content": "继续核对"},
            "resume-with-plan",
        )
    saver, context = runtime(harness_workspace, resumed)
    update = scope_context(context, {"messages": []}, "")
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, conversation_id)
        apply_inputs_locked(session, conversation, task, session.get(AgentRun, resumed.run.id))
        assert task.plan_revision == 3
        assert not spec.handler(
            session,
            conversation,
            task,
            SimpleNamespace(run_id=resumed.run.id),
            spec.args_schema(steps=STEPS),
            settings,
        )["updated"]
        assert task.plan_revision == 3
    update = scope_context(
        context,
        {"messages": update["messages"], "applied_input_revision": 2, "context_initialized": True},
        "",
    )
    plan = next(
        message for message in update["messages"] if message.id == f"task-plan:{accepted.task.id}"
    )
    assert json.loads(plan.content) == {"task_plan": {"revision": "3", "steps": STEPS}}
    assert saver.get_tuple(saver._config()) is None


def test_reanswer_revision_and_plan_writes_share_task_revision(harness_workspace):
    from tests.integration.standard.assistant.test_global_assistant_tasks import execute_reply

    conversation, accepted = new_task(harness_workspace)
    execute_reply(harness_workspace, accepted)
    factory, settings, _model = harness_workspace
    spec = get_spec("runtime__update_plan")
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        current = session.get(AgentConversation, conversation.id)
        spec.handler(
            session,
            current,
            task,
            SimpleNamespace(run_id=accepted.run.id),
            spec.args_schema(steps=STEPS),
            settings,
        )
        assert task.plan_revision == 2
    with factory() as session:
        revised = task_service(session, settings).revise_discussion(
            conversation.id,
            accepted.message.id,
            {"kind": "regenerate", "row_version": "1"},
            "reanswer-with-plan",
        )
        assert revised.task.plan.revision == 3
        assert [step.model_dump() for step in revised.task.plan.steps] == STEPS
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        current = session.get(AgentConversation, conversation.id)
        operation = SimpleNamespace(run_id=revised.run.id)
        assert not spec.handler(
            session, current, task, operation, spec.args_schema(steps=STEPS), settings
        )["updated"]
        changed = [{"title": "复核答复", "status": "done"}]
        assert spec.handler(
            session, current, task, operation, spec.args_schema(steps=changed), settings
        ) == {"updated": True, "plan_revision": "4", "steps": changed}
