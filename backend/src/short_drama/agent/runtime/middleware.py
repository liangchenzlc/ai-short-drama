"""Framework context, source-aware summaries and per-call Skill tool dependencies."""

import asyncio
import json
from contextlib import nullcontext
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware, SummarizationMiddleware, hook_config
from langchain.agents.middleware.types import ExtendedModelResponse, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage
from langchain_core.messages.utils import convert_to_openai_messages
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import Command

from short_drama.agent.context.attachments import message_attachment_keys
from short_drama.agent.context.budget import (
    MIN_ASSISTANT_OUTPUT_TOKENS,
    SAFETY_TOKENS,
    estimate_input_tokens,
    input_limit,
    wire_tool_counts,
)
from short_drama.agent.context.capabilities import (
    budget_output_reserve,
    compaction_keep_tokens,
    compaction_trigger_tokens,
    context_profile,
    request_output_tokens,
)
from short_drama.agent.context.graph import scope_context
from short_drama.agent.context.tool_results import (
    PRUNE_MINIMUM_TOKENS,
    PRUNE_PROTECT_TOKENS,
    compact_aged_tool_results,
    compact_tool_message,
)
from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.gateway.requests import project_model_input
from short_drama.agent.runtime.context import execution_scope, model_compaction
from short_drama.agent.runtime.summarization import BoundedSummary
from short_drama.agent.tools.contracts import SCRIPT_RUNNER_TOOLS
from short_drama.core.exceptions import Conflict


class ExecutionMiddleware(AgentMiddleware):
    def __init__(self, resources, *, child=False):
        self.resources = resources
        self.child = child

    def _check_scope(self):
        if self.child and execution_scope.get() is None:
            raise Conflict("子图执行缺少已持久关联的执行范围")

    async def awrap_model_call(self, request, handler):
        from short_drama.service.assistant.execution.tools import AgentToolExecutionService

        self._check_scope()
        service = AgentToolExecutionService(request.runtime.context)
        info = request.runtime.execution_info
        identity = {
            "thread_id": info.thread_id,
            "checkpoint_id": info.checkpoint_id,
            "checkpoint_ns": info.checkpoint_ns,
            "task_id": info.task_id,
        }
        signature, saved = await asyncio.to_thread(service.model_input, request.state, identity)
        if signature is None:
            # The saved graph may have paused between context refresh and the model call.
            return ExtendedModelResponse(
                model_response=ModelResponse(result=[]),
                command=Command(update={"jump_to": "model", "tool_failure_streak": {}}),
            )
        if saved is not None:
            return saved
        permitted = set(request.state.get("permitted_tool_names", []))
        token = self.resources.model_state.set(request.state)
        compaction_token = model_compaction.set([])
        try:
            response = await handler(
                request.override(tools=[tool for tool in request.tools if tool.name in permitted])
            )
            message = response if isinstance(response, AIMessage) else response.result[-1]
            if keys := message_attachment_keys(request.state["messages"]):
                message.additional_kwargs["subject_keys"] = sorted(keys)
            await asyncio.to_thread(service.model_result, signature, message)
            return response
        finally:
            self.resources.model_state.reset(token)
            model_compaction.reset(compaction_token)

    async def awrap_tool_call(self, request, handler):
        # task 子图拥有独立的 subtask_slots，内部工具再申请 tool_slots，避免父子共用同一信号量死锁。
        slot = (
            nullcontext()
            if request.tool_call["name"] == "task"
            else request.runtime.context.tool_slots
        )
        if isinstance(slot, asyncio.Semaphore):
            async with slot:
                return await self._execute_tool_call(request, handler)
        return await self._execute_tool_call(request, handler)

    async def _execute_tool_call(self, request, handler):
        from short_drama.agent.core.access import LeaseLost
        from short_drama.core.exceptions import BusinessError
        from short_drama.service.assistant.execution.tools import AgentToolExecutionService

        self._check_scope()
        service = AgentToolExecutionService(request.runtime.context)
        operation_id, saved = await asyncio.to_thread(
            service.start_tool, request.tool_call, request.state
        )
        if saved is not None:
            return saved
        if request.runtime.context.events is not None:
            await asyncio.to_thread(request.runtime.context.events.operation_content, operation_id)
        try:
            from short_drama.agent.sandbox.backend import sandbox_call

            token = sandbox_call.set(
                (request.runtime.context, request.tool_call["id"], request.tool_call["name"])
            )
            try:
                output = await handler(request)
            finally:
                sandbox_call.reset(token)
        except LeaseLost:
            raise
        except BusinessError as error:
            output = ToolMessage(
                content=json.dumps(
                    {
                        "error": {
                            "code": error.code,
                            "message": error.message,
                            "details": getattr(error, "details", {}),
                        }
                    },
                    ensure_ascii=False,
                ),
                name=request.tool_call["name"],
                tool_call_id=request.tool_call["id"],
                status="error",
            )
        output = await asyncio.to_thread(self.resources.prepare_result, operation_id, output)
        if request.runtime.context.events is not None:
            message = (
                next(item for item in output.update["messages"] if isinstance(item, ToolMessage))
                if hasattr(output, "update")
                else output
            )
            if message.status != "error":
                await asyncio.to_thread(
                    request.runtime.context.events.operation_content,
                    operation_id,
                    result=message.content,
                )
        return await asyncio.to_thread(service.finish_tool, operation_id, output)


class TaskScopeMiddleware(AgentMiddleware):
    async def awrap_tool_call(self, request, handler):
        if request.tool_call["name"] != "task":
            return await handler(request)
        context = request.runtime.context
        scope_id = await asyncio.to_thread(
            context.scopes.for_delegation,
            context.run_id,
            context.scope_id,
            request.tool_call["id"],
            fence=context.fence,
        )
        async with context.subtask_slots:
            token = execution_scope.set(scope_id)
            try:
                return await handler(request)
            finally:
                execution_scope.reset(token)


def _prefix_pinned_context(messages):
    prefix = [
        message for message in messages if message.additional_kwargs.get("context_prefix_pinned")
    ]
    return sorted(
        prefix,
        key=lambda message: not (message.id or "").startswith("core-memory:"),
    )


def _pinned_context(messages):
    pinned = [
        message for message in messages if message.additional_kwargs.get("task_context_pinned")
    ]
    return sorted(
        pinned,
        key=lambda message: (
            isinstance(message, HumanMessage) and (message.id or "").startswith("task-sources:")
        ),
    )


class ContextMiddleware(AgentMiddleware):
    def __init__(self, *, child=False):
        self.child = child

    async def awrap_model_call(self, request, handler):
        # 核心记忆与会话摘要保持在前部（稳定前缀缓存），任务态上下文保持在末尾。
        return await handler(
            request.override(
                messages=[
                    *_prefix_pinned_context(request.messages),
                    *[
                        message
                        for message in request.messages
                        if not message.additional_kwargs.get("context_prefix_pinned")
                        and not message.additional_kwargs.get("task_context_pinned")
                    ],
                    *_pinned_context(request.messages),
                ]
            )
        )

    async def abefore_model(self, state, runtime):
        if self.child and execution_scope.get() is None:
            raise Conflict("子图执行缺少已持久关联的执行范围")
        # ExecutionInfo 的末段属于当前 middleware 节点，前缀才是图的持久命名空间。
        namespace = runtime.execution_info.checkpoint_ns.rpartition("|")[0]
        return await asyncio.to_thread(scope_context, runtime.context, state, namespace)

    @hook_config(can_jump_to=["model"])
    async def aafter_model(self, state, runtime):
        from short_drama.service.assistant.execution.tools import AgentToolExecutionService

        message = state["messages"][-1]
        if isinstance(message, AIMessage) and not message.tool_calls:
            if await asyncio.to_thread(
                AgentToolExecutionService(runtime.context).pending_input, state
            ):
                return {"jump_to": "model"}
        return None


def _pinned_pairs(messages, activations):
    operations = {
        item["body_operation_id"]
        for item in activations
        if item.get("active") and item.get("body_operation_id")
    }
    skill_call_ids = set()
    for message in messages:
        if (
            isinstance(message, ToolMessage)
            and message.name == "runtime__load_skill"
            and message.status != "error"
        ):
            result = json.loads(message.content)
            if result.get("instructions") and result.get("body_operation_id") in operations:
                skill_call_ids.add(message.tool_call_id)
    call_ids = set(skill_call_ids)
    group_ids = set()
    for message in messages:
        if isinstance(message, AIMessage) and any(
            call["id"] in skill_call_ids for call in message.tool_calls
        ):
            group_ids.add(message.id)
            call_ids.update(call["id"] for call in message.tool_calls)
    paired = {message.tool_call_id for message in messages if isinstance(message, ToolMessage)}
    if not call_ids.issubset(paired):
        raise Conflict("活动方法的工具调用组不完整")
    last_ai_id = next((m.id for m in reversed(messages) if isinstance(m, AIMessage)), None)
    pinned = []
    for message in messages:
        if message.id in group_ids:
            pinned.append(message)
        elif isinstance(message, ToolMessage) and message.tool_call_id in call_ids:
            if (
                message.tool_call_id not in skill_call_ids
                and last_ai_id is not None
                and last_ai_id not in group_ids
            ):
                pinned.append(compact_tool_message(message) or message)
            else:
                pinned.append(message)
    return pinned


class SkillSummarizationMiddleware(AgentMiddleware):
    def __init__(self, *, model, trigger=None, keep=None, trim_tokens_to_summarize=None):
        self.model, self.trigger, self.keep = model, trigger, keep
        self.trim_tokens_to_summarize = trim_tokens_to_summarize

    async def awrap_model_call(self, request, handler):
        callbacks = getattr(request.model, "model_callbacks", None)
        scope = getattr(callbacks, "input_scope", None)
        with scope(request.messages) if scope is not None else nullcontext():
            try:
                return await self._summarize(request, handler)
            except AgentGatewayError as error:
                facts = error.context_budget or {}
                if (
                    error.code == "agent_context_budget_exhausted"
                    and error.requests == 0
                    and not error.accepted_unknown
                    and facts.get("phase") == "main"
                    and facts.get("source") == "assistant"
                ):
                    limit = facts["input_limit_tokens"]
                    ceiling = (
                        limit - max(0, facts["estimated_input_tokens"] - limit) - SAFETY_TOKENS
                    )
                    return await self._summarize(request, handler, input_ceiling=ceiling)
                if (
                    error.code == "agent_provider_context_exceeded"
                    and error.requests == 1
                    and not error.accepted_unknown
                ):
                    snapshot = getattr(request.model, "snapshot", {})
                    window = context_profile(snapshot)["context_window_tokens"]
                    reserve = budget_output_reserve(snapshot, "assistant")
                    limit = input_limit(reserve, context_window=window)
                    current = estimate_input_tokens(
                        project_model_input(
                            request.model,
                            [
                                *([request.system_message] if request.system_message else []),
                                *request.messages,
                            ],
                            tools=request.tools,
                            settings=request.model_settings,
                        ),
                        references=True,
                    )
                    ceiling = max(MIN_ASSISTANT_OUTPUT_TOKENS, min(limit, current) // 2)
                    return await self._summarize(request, handler, input_ceiling=ceiling)
                raise

    async def _summarize(self, request, handler, *, input_ceiling=None):
        state, messages = request.state, request.messages
        prefix_messages = _prefix_pinned_context(messages)
        context_messages = _pinned_context(messages)
        pinned = [
            *prefix_messages,
            *_pinned_pairs(messages, state.get("skill_activations", [])),
            *context_messages,
        ]
        pinned_by_id = {message.id: message for message in pinned}
        pinned_ids = set(pinned_by_id)
        unpinned = [message for message in messages if message.id not in pinned_ids]
        snapshot = getattr(request.model, "snapshot", {})
        callbacks = getattr(request.model, "model_callbacks", None)
        requested_output = request.model_settings.get(
            "agent_output_tokens", getattr(callbacks, "max_output_tokens", None)
        )
        wire_output = request_output_tokens(snapshot, "assistant", requested_output)
        output = budget_output_reserve(snapshot, "assistant", requested_output)
        window = context_profile(snapshot)["context_window_tokens"]
        limit = input_limit(output, context_window=window)
        if input_ceiling is not None:
            limit = min(limit, input_ceiling)

        def project(retained):
            return project_model_input(
                request.model,
                retained,
                tools=request.tools,
                settings=request.model_settings,
                output_tokens=wire_output,
            )

        original_ids = {message.id for message in messages}

        def retained_messages(history):
            history = list(history)
            by_id = {
                message.id: message for message in history if not isinstance(message, RemoveMessage)
            }
            kept = set(by_id)
            return [
                *prefix_messages,
                *[
                    message
                    for message in history
                    if not isinstance(message, RemoveMessage) and message.id not in original_ids
                ],
                *[
                    by_id.get(message.id, pinned_by_id.get(message.id, message))
                    for message in messages
                    if message.id in kept | pinned_ids
                    and not message.additional_kwargs.get("context_prefix_pinned")
                    and not message.additional_kwargs.get("task_context_pinned")
                ],
                *context_messages,
            ]

        exact_cache: dict[tuple[int, ...], int] = {}

        def count(history):
            key = tuple(id(item) for item in history)
            cached = exact_cache.get(key)
            if cached is not None:
                return cached
            retained = [
                *([request.system_message] if request.system_message else []),
                *retained_messages(history),
            ]
            value = estimate_input_tokens(
                project(retained),
                references=True,
            )
            exact_cache[key] = value
            return value

        fixed = count([])

        def _message_delta_tokens(message) -> int:
            if isinstance(message, RemoveMessage):
                return 0
            wire = convert_to_openai_messages([message])
            extra = message.additional_kwargs.get("reasoning_content")
            if isinstance(extra, str) and extra and wire:
                wire[0]["reasoning_content"] = extra
            return estimate_input_tokens({"messages": wire}, references=True)

        delta_cache: dict[int, int] = {}

        def fast_count(history):
            total = fixed
            for message in history:
                if isinstance(message, RemoveMessage):
                    continue
                message_id = id(message)
                cost = delta_cache.get(message_id)
                if cost is None:
                    cost = _message_delta_tokens(message)
                    delta_cache[message_id] = cost
                total += cost
            return total

        def reject(phase, estimated):
            return AgentGatewayError(
                "agent_context_budget_exhausted",
                context_budget={
                    "phase": phase,
                    "source": "assistant",
                    "context_window_tokens": window,
                    "reserved_output_tokens": output,
                    "input_limit_tokens": limit,
                    "fixed_estimated_input_tokens": fixed,
                    "fixed_kind": "system_tools_and_pinned",
                    "estimated_input_tokens": estimated,
                    "message_count": len(messages),
                    **wire_tool_counts(convert_to_openai_messages(messages)),
                },
            )

        if output < MIN_ASSISTANT_OUTPUT_TOKENS:
            raise reject("fixed", fixed)
        if fixed >= input_limit(MIN_ASSISTANT_OUTPUT_TOKENS, context_window=window):
            raise reject("fixed", fixed)
        if fixed >= limit and input_ceiling is None:
            # Keep the fixed input intact; only reduce the output cap when it would crowd it out.
            available = input_limit(0, context_window=window) - max(fixed + 1, count(unpinned))
            reduced = max(MIN_ASSISTANT_OUTPUT_TOKENS, available)
            if reduced < output:
                if (state.get("output_recovery") or {}).get("next_output_tokens") is not None:
                    raise AgentGatewayError("agent_reasoning_output_limit")
                output = reduced
                if wire_output is not None and output < wire_output:
                    wire_output = output
                    request = request.override(
                        model_settings={**request.model_settings, "agent_output_tokens": output}
                    )
                exact_cache.clear()
                limit = input_limit(output, context_window=window)
                if fixed < limit and count(unpinned) <= limit:
                    return await handler(request)
        if fixed >= limit:
            raise reject("fixed", fixed)
        trigger = (
            ("tokens", 1)
            if input_ceiling is not None
            else self.trigger or ("tokens", compaction_trigger_tokens(fixed=fixed, limit=limit))
        )
        keep = (
            ("messages", 1)
            if input_ceiling is not None
            else self.keep or ("tokens", compaction_keep_tokens(fixed=fixed, limit=limit))
        )
        if input_ceiling is None and trigger[0] == "tokens":
            current_tokens = count(unpinned)
            if current_tokens >= trigger[1]:
                micro_compacted, changed = compact_aged_tool_results(
                    unpinned, keep_recent_ai_turns=2
                )
                if changed:
                    micro_tokens = count(micro_compacted)
                    if micro_tokens < trigger[1] and micro_tokens <= limit:
                        compacted = [
                            RemoveMessage(id=REMOVE_ALL_MESSAGES),
                            *retained_messages(micro_compacted),
                        ]
                        retained = [m for m in compacted if not isinstance(m, RemoveMessage)]
                        return await self._finish_compaction(
                            request, handler, state, compacted, retained
                        )
            elif current_tokens >= fixed + int(max(0, trigger[1] - fixed) * 0.75):
                micro_compacted, changed = compact_aged_tool_results(
                    unpinned,
                    keep_recent_ai_turns=2,
                    protect_recent_tokens=PRUNE_PROTECT_TOKENS,
                    min_reclaim_tokens=PRUNE_MINIMUM_TOKENS,
                )
                if changed:
                    micro_tokens = count(micro_compacted)
                    if micro_tokens < current_tokens and micro_tokens <= limit:
                        compacted = [
                            RemoveMessage(id=REMOVE_ALL_MESSAGES),
                            *retained_messages(micro_compacted),
                        ]
                        retained = [m for m in compacted if not isinstance(m, RemoveMessage)]
                        return await self._finish_compaction(
                            request, handler, state, compacted, retained
                        )
        # 微压缩未能降回阈值以下时，必须把原始 unpinned 交给 LLM 摘要器，避免丢证据。
        summary_input = unpinned
        last_group = next(
            (
                index
                for index in range(len(unpinned) - 1, -1, -1)
                if isinstance(unpinned[index], AIMessage)
            ),
            max(0, len(unpinned) - 1),
        )
        boundary = next(
            (
                message
                for message in reversed(context_messages)
                if isinstance(message, HumanMessage)
            ),
            None,
        )
        retention_limit = keep[1] if keep[0] == "tokens" else limit
        if boundary is not None and count(unpinned[last_group:]) > retention_limit:
            projected = project(unpinned[last_group:])
            # 当前待交付像素须保留真实组；仅纯文本大组可由已有目标Human划公开边界。
            if estimate_input_tokens(projected, references=True) == estimate_input_tokens(
                projected
            ):
                summary_input = [*unpinned, boundary]
                keep = ("messages", 1)
        helper = BoundedSummary(self.model, context=getattr(request.runtime, "context", None))
        # Native retention counts the same fixed envelope; reserve its cost in both thresholds.
        summarizer = SummarizationMiddleware(
            model=self.model,
            token_counter=fast_count,
            trigger=trigger,
            keep=keep,
            trim_tokens_to_summarize=self.trim_tokens_to_summarize,
            summarizer=helper.summarize,
        )
        result = await summarizer.abefore_model(
            {**state, "messages": summary_input}, request.runtime
        )
        if result is None:
            if input_ceiling is not None or count(unpinned) > limit:
                raise reject("post_summary", count(unpinned))
            return await handler(request)
        estimated = count(result["messages"])
        if estimated > limit:
            recent = unpinned[last_group:]
            projected = project(recent)
            media_group = (
                recent
                if estimate_input_tokens(projected, references=True)
                != estimate_input_tokens(projected)
                else []
            )
            media_ids = {item.id for item in media_group}
            retry_messages = [
                item
                for item in retained_messages(result["messages"])
                if item.id not in pinned_ids | media_ids
            ]
            try:
                summary = await helper.summarize(
                    retry_messages, {"metadata": {"lc_source": "summarization"}}
                )
            except AgentGatewayError as error:
                if error.code == "agent_context_budget_exhausted":
                    raise reject("post_summary", estimated) from None
                raise
            result = {
                "messages": [
                    RemoveMessage(id=REMOVE_ALL_MESSAGES),
                    HumanMessage(
                        content=summary,
                        id=f"summary-retry:{uuid4().hex}",
                        additional_kwargs={"lc_source": "summarization"},
                    ),
                    *media_group,
                ]
            }
        kept = {
            message.id for message in result["messages"] if not isinstance(message, RemoveMessage)
        }
        sources, activations, subjects = set(), set(), set()
        for message in unpinned:
            if message.id not in kept:
                sources.update(message.additional_kwargs.get("source_message_ids", []))
                activations.update(message.additional_kwargs.get("skill_activation_ids", []))
                subjects.update(message.additional_kwargs.get("subject_keys", []))
        for message in result["messages"]:
            if message.additional_kwargs.get("lc_source") == "summarization":
                message.additional_kwargs.update(
                    source_message_ids=sorted(sources),
                    skill_activation_ids=sorted(activations),
                    subject_keys=sorted(subjects),
                    summary_helper_calls=helper.calls,
                )
        # 真实调用组保持原顺序，内部上下文统一放末尾。
        compacted = [
            RemoveMessage(id=REMOVE_ALL_MESSAGES),
            *retained_messages(result["messages"]),
        ]
        retained = [message for message in compacted if not isinstance(message, RemoveMessage)]
        if input_ceiling is not None and count(
            [message for message in retained if message.id not in pinned_ids]
        ) >= count(unpinned):
            raise reject("post_summary", count(unpinned))
        if count([message for message in retained if message.id not in pinned_ids]) > limit:
            raise reject(
                "post_summary",
                count([message for message in retained if message.id not in pinned_ids]),
            )
        return await self._finish_compaction(request, handler, state, compacted, retained)

    async def _finish_compaction(self, request, handler, state, compacted, retained):
        response = await handler(
            request.override(messages=retained, state={**state, "messages": retained})
        )
        # Framework composition unwraps inner Commands before Execution sees the response.
        pending = model_compaction.get()
        if pending is not None:
            pending.extend(retained)
        if isinstance(response, AIMessage):
            response = ModelResponse(result=[response])
        return ExtendedModelResponse(
            model_response=response,
            command=Command(update={"messages": [*compacted, *response.result]}),
        )


def required_skill_tools(state):
    return {
        name
        for item in state.get("skill_activations", [])
        if item.get("active")
        for name in item["skill"].get("required_tools", [])
    }


def skill_script_tools(state):
    if any(
        item.get("active") and item.get("has_scripts")
        for item in state.get("skill_activations", [])
    ):
        return set(SCRIPT_RUNNER_TOOLS)
    return set()


class SkillToolsMiddleware(AgentMiddleware):
    def __init__(self, tools):
        self.available_tools = {tool.name: tool for tool in tools}

    async def awrap_model_call(self, request, handler):
        context = request.runtime.context
        permitted = set(request.state.get("permitted_tool_names", []))
        required = required_skill_tools(request.state)
        chosen = {tool.name for tool in request.tools}
        extra = []
        for name in sorted(required - chosen):
            spec = context.tool_lookup(name)
            if spec is None or name not in permitted or name not in self.available_tools:
                raise Conflict("当前范围缺少方法所需工具：" + name)
            extra.append(self.available_tools[name])
        already = chosen | required
        for name in sorted(skill_script_tools(request.state) - already):
            if (
                name in permitted
                and name in self.available_tools
                and context.tool_lookup(name) is not None
            ):
                extra.append(self.available_tools[name])
        return await handler(request.override(tools=[*request.tools, *extra]))
