"""Checkpointed length continuation, independent of cumulative token/call meters."""

import asyncio

from langchain.agents.middleware import AgentMiddleware, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from short_drama.agent.context.capabilities import request_output_tokens
from short_drama.agent.context.tool_results import result_evidence
from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.runtime.model_ledger import RunModelLedger
from short_drama.utils.json_digest import digest


def recovery_update(state, snapshot):
    message = state["messages"][-1]
    revision, epoch = state.get("applied_input_revision", 0), state.get("memory_epoch", 0)
    saved = state.get("output_recovery") or {}
    recovery = (
        dict(saved)
        if saved.get("input_revision", 0) == revision and saved.get("memory_epoch", 0) == epoch
        else {}
    )
    recovery.update(input_revision=revision, memory_epoch=epoch)
    recovery.setdefault("fragments", [])
    info = (
        message.response_metadata.get("output_recovery") if isinstance(message, AIMessage) else None
    )
    if info is None:
        recovery.pop("next_output_tokens", None)
        recovery.pop("tool_attempts", None)
        return {"output_recovery": recovery}
    call_id, kind = info["model_call_id"], info["kind"]
    if recovery.get("last_call_id") != call_id:
        if kind == "reasoning":
            current = info["max_output_tokens"]
            increased = request_output_tokens(snapshot, "assistant", current * 2)
            if increased <= current:
                raise AgentGatewayError("agent_reasoning_output_limit")
            recovery["next_output_tokens"] = increased
        elif kind == "tool_arguments":
            recovery["tool_attempts"] = recovery.get("tool_attempts", 0) + 1
        else:
            recovery["tool_attempts"] = 0
        if message.text.strip():
            fingerprint = digest(message.text)
            repeated = (
                recovery.get("repeated_text", 0) + 1
                if recovery.get("text_hash") == fingerprint
                else 0
            )
            if repeated >= 2:
                raise AgentGatewayError("agent_output_no_progress")
            if not repeated:
                recovery["fragments"] = [*recovery["fragments"], call_id]
            recovery.update(text_hash=fingerprint, repeated_text=repeated)
            if not repeated:
                recovery["tool_attempts"] = 0
        if recovery.get("tool_attempts", 0) >= 3:
            raise AgentGatewayError("agent_output_no_progress")
        recovery["last_call_id"] = call_id
    instructions = (
        "上一轮工具参数达到输出长度限制，残缺调用未执行。请拆成更小的完整工具调用，不要重复大参数。"
        if kind == "tool_arguments"
        else "上一轮达到输出长度限制。请继续完成当前任务；只输出后续内容，不重复已经输出的正文。"
    )
    return {
        "output_recovery": recovery,
        "messages": [HumanMessage(content=instructions, id=f"output-continue:{call_id}")],
        "jump_to": "model",
    }


def tool_failure_update(state):
    results = []
    for message in reversed(state["messages"]):
        if message.additional_kwargs.get("task_context_pinned"):
            continue
        if not isinstance(message, ToolMessage):
            break
        results.append(message)
    previous = state.get("tool_failure_streak") or {}
    if not results:
        return {"tool_failure_streak": {}}
    calls = {
        call["id"]: call
        for message in state["messages"]
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    }
    group = sorted(message.tool_call_id for message in results)
    if previous.get("group") == group:
        return {"tool_failure_streak": previous}
    seen = list(previous.get("evidence", []))
    progressed = False
    for message in results:
        fingerprint = _tool_evidence(message, calls[message.tool_call_id])
        if fingerprint is not None and fingerprint not in seen:
            seen.append(fingerprint)
            progressed = True
    count = 0 if progressed else previous.get("count", 0) + 1
    if count >= 3:
        raise AgentGatewayError("agent_tool_no_progress")
    return {"tool_failure_streak": {"evidence": seen[-32:], "count": count, "group": group}}


def _tool_evidence(message, call):
    if message.status == "error":
        return None
    evidence = message.additional_kwargs.get("tool_result_evidence") or result_evidence(
        message.content
    )
    if evidence is None:
        return None
    arguments = {key: value for key, value in call["args"].items() if key != "purpose"}
    return digest([message.name or "", arguments, evidence])


class OutputRecoveryMiddleware(AgentMiddleware):
    def __init__(self, snapshot):
        self.snapshot = snapshot

    async def abefore_model(self, state, runtime):
        if not state.get("output_recovery"):
            await asyncio.to_thread(RunModelLedger(runtime.context).recovery_state, None)
        return tool_failure_update(state)

    async def awrap_model_call(self, request, handler):
        output = (request.state.get("output_recovery") or {}).get("next_output_tokens")
        if output is not None:
            request = request.override(
                model_settings={**request.model_settings, "agent_output_tokens": output}
            )
        return await handler(request)

    @hook_config(can_jump_to=["model"])
    async def aafter_model(self, state, runtime):
        if state.get("jump_to") == "model":
            return {"jump_to": "model", "output_recovery": {}}
        update = recovery_update(state, self.snapshot)
        ledger = RunModelLedger(runtime.context)
        if update.get("jump_to"):
            await asyncio.to_thread(
                ledger.recovery_state,
                "output_continuation",
                update["output_recovery"]["last_call_id"],
            )
        else:
            await asyncio.to_thread(ledger.recovery_state, None)
            if (
                runtime.context.scope_id != runtime.context.root_scope_id
                and update["output_recovery"].get("fragments")
                and not state["messages"][-1].tool_calls
            ):
                from short_drama.service.assistant.execution.tools import AgentToolExecutionService

                message = state["messages"][-1]
                content, _ = await asyncio.to_thread(
                    AgentToolExecutionService(runtime.context).model_output,
                    {**state, **update},
                    message,
                )
                update["messages"] = [message.model_copy(update={"content": content})]
        return update
