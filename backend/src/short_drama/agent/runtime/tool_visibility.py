"""Mode-aware tool filtering without mutating system_message (preserves prompt cache prefix)."""

from langchain.agents.middleware import AgentMiddleware

from short_drama.agent.tools.registry import default_tool_names


class ToolVisibilityMiddleware(AgentMiddleware):
    def __init__(self, tools):
        self.available_tools = {tool.name: tool for tool in tools}

    async def awrap_model_call(self, request, handler):
        mode = request.state.get("execution_mode")
        permitted = set(request.state.get("permitted_tool_names", [])) & self.available_tools.keys()
        enabled = default_tool_names(mode) | set(request.state.get("enabled_tool_names", []))
        visible = enabled & permitted
        return await handler(
            request.override(tools=[tool for tool in request.tools if tool.name in visible])
        )
