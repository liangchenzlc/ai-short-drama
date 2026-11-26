"""Order a same-turn delivery registration before its standard workbench writes."""

import asyncio
from dataclasses import replace

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage

from short_drama.agent.tools.contracts import STANDARD_TOOL


class StandardDeliveryOrderMiddleware(AgentMiddleware):
    def __init__(self, plan_tool):
        self.plan_tool = plan_tool
        self._lock = asyncio.Lock()
        self._registration = (None, None)

    async def awrap_tool_call(self, request, handler):
        call = request.tool_call
        if call["name"] not in {STANDARD_TOOL, self.plan_tool.name}:
            return await handler(request)
        turn = next(
            (msg for msg in reversed(request.state["messages"]) if isinstance(msg, AIMessage)), None
        )
        calls = turn.tool_calls if turn else ()
        if not any(item["id"] == call["id"] for item in calls) or not any(
            item["name"] == STANDARD_TOOL for item in calls
        ):
            return await handler(request)
        plan = next(
            (
                item
                for item in calls
                if item["name"] == self.plan_tool.name and item["args"].get("delivery") is not None
            ),
            None,
        )
        if plan is None or (call["name"] != STANDARD_TOOL and call["id"] != plan["id"]):
            return await handler(request)

        is_plan = call["id"] == plan["id"]
        async with self._lock:
            plan_id, result = self._registration
            if plan_id != plan["id"]:
                # Either branch can run the prerequisite; recovery uses its original tool receipt.
                result = await handler(
                    request
                    if is_plan
                    else replace(
                        request,
                        tool_call=plan,
                        tool=self.plan_tool,
                        runtime=replace(request.runtime, tool_call_id=plan["id"]),
                    )
                )
                self._registration = (plan["id"], result)
        return result if is_plan else await handler(request)
