"""Framework injection is hidden from the one business argument schema."""

import asyncio
from copy import deepcopy
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool

from short_drama.agent.context.business_scope import assistant_invocation_locked
from short_drama.agent.tools.contracts import (
    ToolSpec,
    compact_json_schema,
    validate_tool_arguments,
)
from short_drama.agent.tools.runtime import create_runtime_tool, execution_locked
from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
from short_drama.service.assistant.operations.invocation import BusinessInvocationService


def create_langchain_tool(spec: ToolSpec, *, description: str | None = None) -> BaseTool:
    description = spec.description if description is None else description
    if isinstance(spec.handler, BaseTool):
        return spec.handler.model_copy(update={"description": description})
    if spec.source == "runtime":
        return create_runtime_tool(spec, description=description)

    async def invoke(runtime: ToolRuntime, **kwargs: Any) -> dict:
        return await invoke_business_tool(
            spec, kwargs, runtime.context, runtime.tool_call_id, runtime.state
        )

    return StructuredTool.from_function(
        coroutine=invoke,
        name=spec.name,
        description=description,
        args_schema=compact_json_schema(spec.args_schema.model_json_schema()),
    )


async def invoke_business_tool(spec, arguments, context, tool_call_id, state=None):
    values = validate_tool_arguments(spec.args_schema, arguments)
    prepared = None
    if spec.prepare is not None:
        prepared = await asyncio.to_thread(spec.prepare, values, context, tool_call_id)
    committed = False
    try:
        if prepared is None:
            result = await asyncio.to_thread(
                _invoke_business_tool, spec, values, context, tool_call_id, state or {}
            )
        else:
            result = await asyncio.to_thread(
                _invoke_business_tool,
                spec,
                values,
                context,
                tool_call_id,
                state or {},
                prepared=prepared,
            )
        committed = True
        return result
    finally:
        if isinstance(prepared, dict) and callable(prepared.get("cleanup")):
            if not committed or not prepared.get("consumed"):
                await asyncio.to_thread(prepared["cleanup"])


def _invoke_business_tool(spec, values, context, tool_call_id, state, prepared=None):
    with context.locked_session() as session:
        conversation, task, run, operation = execution_locked(session, context, tool_call_id)
        identity = assistant_invocation_locked(session, conversation, task, run, operation)
        mutating = spec.effect in {"write", "submit"}
        first_execution = operation.business_invocation_id is None
        proofs = {}
        mode = (task.execution_target or {}).get("mode")
        if mutating and first_execution and mode in {"standard", "infinite_canvas"}:
            from short_drama.service.assistant.execution.delivery import guard_selected_skills

            proofs = guard_selected_skills(session, task, run, operation, state)
        session.info["assistant_operation"] = operation
        if prepared is not None:
            session.info["tool_prepared"] = prepared
        try:
            result = BusinessInvocationService(session, context.settings).execute_locked(
                identity,
                spec.name,
                values,
                spec.handler,
                mutating=mutating,
            )
        finally:
            session.info.pop("tool_prepared", None)
        operation.business_invocation_id = (
            int(result["business_invocation_id"]) if result.get("business_invocation_id") else None
        )
        operation.result_refs = result.get("result_refs", [])
        if operation.business_invocation_id:
            receipt = session.get(BusinessToolInvocation, operation.business_invocation_id)
            if proofs:
                result = {**result, "skill_deliveries": list(proofs.values())}
                receipt.result = deepcopy(result)
            operation.changes = deepcopy(receipt.changes)
        return result
