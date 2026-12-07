"""Wait for previously admitted native tasks; never invoke submission."""

import asyncio
from typing import Annotated, Any

from langchain.tools import ToolRuntime
from langchain_core.tools import StructuredTool
from langgraph.types import interrupt
from pydantic import Field, model_validator

from short_drama.agent.tools.contracts import ToolSpec, validate_tool_arguments
from short_drama.agent.tools.media_generation.wait_generation_description import DESCRIPTION
from short_drama.schemas.base import Identifier, InputModel


class WaitGenerationRequest(InputModel):
    generation_ids: Annotated[
        list[Identifier],
        Field(
            min_length=1,
            max_length=16,
            description="已受理生成回执中的 generation_id；仅等待已有任务，不自动提交任务。",
        ),
    ]

    @model_validator(mode="after")
    def unique_ids(self):
        if len(set(self.generation_ids)) != len(self.generation_ids):
            raise ValueError("生成任务身份不能重复")
        return self


async def wait_generation(runtime: ToolRuntime, **kwargs: Any):
    values = validate_tool_arguments(WaitGenerationRequest, kwargs)
    context = runtime.context
    wait = await asyncio.to_thread(
        context.waits.inspect_and_register,
        run_id=context.run_id,
        scope_id=context.scope_id,
        tool_call_id=runtime.tool_call_id,
        generation_ids=values.generation_ids,
        fence=context.fence,
    )
    if wait.satisfied_without_interrupt:
        return wait.result
    interrupt({"kind": "generation", "wait_operation_id": str(wait.operation_id)})
    return await asyncio.to_thread(
        context.waits.read_result, wait.operation_id, fence=context.fence
    )


runtime__wait_generation = StructuredTool.from_function(
    coroutine=wait_generation,
    name="runtime__wait_generation",
    description=DESCRIPTION,
    args_schema=WaitGenerationRequest.model_json_schema(),
)
SPEC = ToolSpec(
    name=runtime__wait_generation.name,
    description=runtime__wait_generation.description,
    args_schema=WaitGenerationRequest,
    handler=runtime__wait_generation,
    effect="wait",
    source="runtime",
)
