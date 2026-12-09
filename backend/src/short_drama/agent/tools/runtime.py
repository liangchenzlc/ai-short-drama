"""Bind real runtime tools to one short transaction per framework invocation."""

import asyncio
import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.types import Command
from pydantic import BaseModel
from sqlalchemy import select

from short_drama.agent.core.access import LeaseLost, lock_run, may_decide
from short_drama.agent.core.fence import owns_execution
from short_drama.agent.runtime.context import merge_activations
from short_drama.agent.task.queries import task_for_run
from short_drama.agent.tools.contracts import (
    ToolSpec,
    compact_json_schema,
    validate_tool_arguments,
)
from short_drama.agent.tools.scope import task_tool_scope
from short_drama.core.exceptions import WorkflowError
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.service.assistant.operations.authorization import (
    require_assistant_capability_locked,
)
from short_drama.service.identity.authentication.actor import business_actor_locked

if TYPE_CHECKING:
    from short_drama.agent.runtime.context import RuntimeContext


@dataclass(frozen=True)
class ToolExecution:
    context: "RuntimeContext"
    tool_call_id: str
    values: BaseModel
    state: dict | None = None
    resource_prepared: dict | None = None


def runtime_spec(
    name: str,
    description: str,
    args_schema: type[BaseModel],
    handler: Callable[..., dict],
    *,
    prepare: Callable[..., dict] | None = None,
    skill_state: bool = False,
    **metadata,
) -> ToolSpec:
    return ToolSpec(
        name,
        description,
        args_schema,
        handler,
        source="runtime",
        prepare=prepare,
        skill_state=skill_state,
        **metadata,
    )


def _compact_skill_message_payload(result: dict) -> dict:
    """Strip persistence-only replay fields and verbose storage metadata from model ToolMessage."""
    slim = {
        key: value
        for key, value in result.items()
        if key not in {"activation_updates", "activation_record"}
    }
    resources = slim.get("resources")
    if isinstance(resources, list):
        slim["resources"] = [
            {
                key: item[key]
                for key in ("path", "kind", "byte_size")
                if key in item and item[key] is not None
            }
            if isinstance(item, dict)
            else item
            for item in resources
        ]
    return slim


def create_runtime_tool(spec: ToolSpec, *, description: str) -> StructuredTool:
    async def invoke(runtime: ToolRuntime, **kwargs: Any) -> dict:
        values = validate_tool_arguments(spec.args_schema, kwargs)
        state = deepcopy(runtime.state) if spec.skill_state else None
        if spec.skill_state and state.get("scope_id") != str(runtime.context.scope_id):
            raise WorkflowError("assistant_skill_scope", "方法状态与当前执行范围不匹配", 409)
        prepared = None
        if spec.prepare is not None:
            prepared = await asyncio.to_thread(
                spec.prepare,
                values,
                runtime.context,
                runtime.tool_call_id,
                **({"state": state} if spec.skill_state else {}),
            )
        result = await asyncio.to_thread(
            execute_tool,
            spec.handler,
            ToolExecution(runtime.context, runtime.tool_call_id, values, state, prepared),
        )
        if not spec.skill_state:
            return result
        previous = {item["id"]: item for item in runtime.state.get("skill_activations", [])}
        return Command(
            update={
                "skill_activations": [
                    item
                    for item in state.get("skill_activations", [])
                    if previous.get(item["id"]) != item
                ],
                "messages": [
                    ToolMessage(
                        content=json.dumps(
                            _compact_skill_message_payload(result), ensure_ascii=False
                        ),
                        name=spec.name,
                        tool_call_id=runtime.tool_call_id,
                        additional_kwargs={
                            "skill_activation_ids": [result["activation_id"]]
                            if result.get("activation_id")
                            else [],
                            "source_message_ids": [
                                item["source_message_id"]
                                for item in state.get("skill_activations", [])
                                if item["id"] == result.get("activation_id")
                            ],
                        },
                    )
                ],
            }
        )

    return StructuredTool.from_function(
        coroutine=invoke,
        name=spec.name,
        description=description,
        args_schema=compact_json_schema(spec.args_schema.model_json_schema()),
    )


def execution_locked(session, context, tool_call_id):
    rows = lock_run(session, context.run_id)
    if rows is None:
        raise WorkflowError("assistant_execution_scope", "执行范围不存在", 403)
    project, conversation, run = rows
    if (
        conversation.owner_user_id != context.owner_id
        or run.initiated_by != context.owner_id
        or not context.fence
        or not context.fence[1]
        or not owns_execution(run, context.fence)
        or not may_decide(session, project, conversation, run)
    ):
        raise LeaseLost()
    task = task_for_run(session, run)
    call = session.scalar(
        select(AgentToolCall).where(
            AgentToolCall.run_id == run.id,
            AgentToolCall.scope_id == context.scope_id,
            AgentToolCall.provider_call_id == tool_call_id,
        )
    )
    operation = (
        session.scalar(
            select(AgentOperation).where(
                AgentOperation.run_id == run.id,
                AgentOperation.scope_id == context.scope_id,
                AgentOperation.tool_call_id == call.id,
            )
        )
        if call is not None
        else None
    )
    if operation is None:
        raise WorkflowError("assistant_tool_call_scope", "工具调用尚未由执行边界登记", 409)
    session.info["actor"] = business_actor_locked(session, context.owner_id, tool_call_id)
    session.info["tool_lookup"] = context.tool_lookup
    require_assistant_capability_locked(
        session,
        context.owner_id,
        context.tool_lookup(operation.tool_name).required_capability,
    )
    task_tool_scope(session, conversation, task, operation)
    return conversation, task, run, operation


def execute_tool(handler, execution: ToolExecution) -> dict:
    context, tool_call_id, values = execution.context, execution.tool_call_id, execution.values
    state, resource_prepared = execution.state, execution.resource_prepared
    with context.locked_session() as session:
        conversation, task, _run, operation = execution_locked(session, context, tool_call_id)
        if resource_prepared is not None and resource_prepared["fence"] != context.fence:
            raise LeaseLost()
        if state is not None:
            call = session.get(AgentToolCall, operation.tool_call_id)
            # 同轮 ToolNode 并发读同一旧状态；在 Run 锁内读取已提交的准入回执。
            receipts = session.scalars(
                select(AgentOperation.result)
                .join(AgentToolCall, AgentToolCall.id == AgentOperation.tool_call_id)
                .where(
                    AgentOperation.run_id == context.run_id,
                    AgentOperation.scope_id == context.scope_id,
                    AgentToolCall.turn_id == call.turn_id,
                    AgentOperation.status.in_(["running", "succeeded"]),
                )
                .with_for_update()
            ).all()
            for receipt in receipts:
                state["skill_activations"] = merge_activations(
                    state.get("skill_activations", []),
                    (receipt or {}).get("activation_updates", []),
                )
            if (operation.result or {}).get("activation_updates") is not None:
                return operation.result
        previous = deepcopy(state.get("skill_activations", [])) if state is not None else []
        result = handler(
            session,
            conversation,
            task,
            operation,
            values,
            context.settings,
            resource_prepared=resource_prepared,
            **({"state": state, "tool_lookup": context.tool_lookup} if state is not None else {}),
        )
        if state is not None:
            prior = {item["id"]: item for item in previous}
            result = {
                **result,
                "activation_updates": [
                    item
                    for item in state.get("skill_activations", [])
                    if prior.get(item["id"]) != item
                ],
            }
            # 正文与状态增量一起提交；失败回滚不占配额，结算前重试复用完整回执。
            operation.result = {**(operation.result or {}), **result}
        return result
