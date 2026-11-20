"""Internal graph-state activation; it never grants a business permission."""

import json
from typing import Annotated, Any

from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.types import Command
from pydantic import Field, ValidationError

from short_drama.agent.tools.context.enable_tools_description import DESCRIPTION
from short_drama.agent.tools.contracts import ToolSpec
from short_drama.core.exceptions import Conflict
from short_drama.schemas.base import InputModel


class EnableToolsInput(InputModel):
    names: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=64, description="当前授权工具目录中的准确名称，可一次启用多个。"
    )


async def enable_tools(runtime: ToolRuntime, **kwargs: Any):
    if runtime.state.get("scope_id") != str(runtime.context.scope_id):
        raise Conflict("工具启用状态与当前执行范围不匹配")
    try:
        values = EnableToolsInput.model_validate(kwargs)
    except ValidationError:
        return _error(runtime.tool_call_id, "names 必须是当前目录中的非空工具名称列表")
    permitted = set(runtime.state.get("permitted_tool_names", [])) & set(
        runtime.context.permitted_tool_names
    )
    names = sorted(set(values.names))
    if not set(names) <= permitted:
        return _error(runtime.tool_call_id, "部分名称不在当前工具目录中，请按最新目录修正")
    if set(names) <= set(runtime.state.get("enabled_tool_names", [])):
        return _error(
            runtime.tool_call_id, "这些工具的参数定义已提供，请直接调用工具推进任务，无需再次启用"
        )
    return Command(
        update={
            "enabled_tool_names": names,
            "messages": [
                ToolMessage(
                    content=json.dumps({"enabled_tools": names}, ensure_ascii=False),
                    name="runtime__enable_tools",
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )


def _error(call_id, message):
    return ToolMessage(
        content=json.dumps(
            {"error": {"code": "agent_tools_unavailable", "message": message}}, ensure_ascii=False
        ),
        name="runtime__enable_tools",
        tool_call_id=call_id,
        status="error",
    )


runtime__enable_tools = StructuredTool.from_function(
    coroutine=enable_tools,
    name="runtime__enable_tools",
    description=DESCRIPTION,
    args_schema=EnableToolsInput.model_json_schema(),
)
SPEC = ToolSpec(
    name=runtime__enable_tools.name,
    description=DESCRIPTION,
    args_schema=EnableToolsInput,
    handler=runtime__enable_tools,
    source="runtime",
    effect="context",
    fixed=True,
    hidden=True,
)
