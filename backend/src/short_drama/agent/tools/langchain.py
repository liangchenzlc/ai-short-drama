"""Framework injection is hidden from the one business argument schema."""

import asyncio
from copy import deepcopy
from typing import Any

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool

from short_drama.agent.context.business_scope import assistant_invocation_locked
from short_drama.agent.tools.contracts import STANDARD_TOOL, ToolSpec, validate_tool_arguments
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
        args_schema=spec.args_schema.model_json_schema(),
    )


async def invoke_business_tool(spec, arguments, context, tool_call_id, state=None):
    values = validate_tool_arguments(spec.args_schema, arguments)
    return await asyncio.to_thread(
        _invoke_business_tool, spec, values, context, tool_call_id, state or {}
    )


def _invoke_business_tool(spec, values, context, tool_call_id, state):
    with context.factory.begin() as session:
        conversation, task, run, operation = execution_locked(session, context, tool_call_id)
        identity = assistant_invocation_locked(session, conversation, task, run, operation)
        mutating = spec.effect in {"write", "submit"}
        first_execution = operation.business_invocation_id is None
        proofs, source_hash = {}, None
        if mutating and first_execution and (task.execution_target or {}).get("mode") == "standard":
            from short_drama.service.assistant.execution.delivery import guard_standard_write

            identity, proofs, source_hash = guard_standard_write(
                session, task, run, operation, values, identity, state
            )
        result = BusinessInvocationService(session, context.settings).execute_locked(
            identity,
            spec.name,
            values,
            spec.handler,
            mutating=mutating,
        )
        if source_hash is not None:
            delivery = {**task.plan["standard_delivery"], "source_hash": source_hash}
            task.plan = {**task.plan, "standard_delivery": delivery}
        operation.business_invocation_id = (
            int(result["business_invocation_id"]) if result.get("business_invocation_id") else None
        )
        operation.result_refs = result.get("result_refs", [])
        if operation.business_invocation_id:
            receipt = session.get(BusinessToolInvocation, operation.business_invocation_id)
            if (
                first_execution
                and spec.name == STANDARD_TOOL
                and task.effective_state.get("creative_turn")
            ):
                from short_drama.service.assistant.operations.creative import write_receipt

                refs = write_receipt(session, task, receipt.changes, operation.result_refs)
                result = {**result, "result_refs": refs}
                receipt.result = deepcopy(result)
                receipt.result_refs = operation.result_refs = refs
            if proofs:
                result = {**result, "skill_deliveries": list(proofs.values())}
                receipt.result = deepcopy(result)
            operation.changes = deepcopy(receipt.changes)
            if first_execution and spec.name == STANDARD_TOOL:
                from short_drama.service.assistant.execution.delivery import (
                    verify_replacement_locked,
                )

                verify_replacement_locked(session, conversation, task, run, values, receipt.changes)
        return result
