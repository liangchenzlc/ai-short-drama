"""Main-model tool discovery without an auxiliary model or user interaction."""

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import SystemMessage

from short_drama.agent.runtime.middleware import required_skill_tools
from short_drama.agent.tools.registry import fixed_tool_names


class ToolVisibilityMiddleware(AgentMiddleware):
    def __init__(self, tools):
        self.available_tools = {tool.name: tool for tool in tools}

    async def awrap_model_call(self, request, handler):
        permitted = set(request.state.get("permitted_tool_names", [])) & self.available_tools.keys()
        enabled = fixed_tool_names() | set(request.state.get("enabled_tool_names", []))
        visible = enabled & permitted
        directory = "\n".join(
            f"- {name}: "
            f"{self.available_tools[name].description.splitlines()[0].removeprefix('用途：')}"
            for name in sorted(permitted - visible - required_skill_tools(request.state))
        )
        system = request.system_message
        if directory:
            text = (
                "以下是当前范围尚未启用完整参数定义的工具目录。需要时调用 runtime__enable_tools，"
                "names 使用目录中的准确名称，可一次启用多个；下一轮自动获得定义后继续执行。"
                "这是内部操作，无需用户确认或等待。当前已提供定义的工具直接调用。\n" + directory
            )
            system = (
                system.model_copy(
                    update={
                        "content": system.content + "\n\n" + text
                        if isinstance(system.content, str)
                        else [*system.content, {"type": "text", "text": text}]
                    }
                )
                if system is not None
                else SystemMessage(content=text)
            )
        return await handler(
            request.override(
                tools=[tool for tool in request.tools if tool.name in visible],
                system_message=system,
            )
        )
