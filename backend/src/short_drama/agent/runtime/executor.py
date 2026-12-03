"""One Worker delivery runs or resumes the complete framework graph."""

import asyncio
import json
import logging
import sys
from dataclasses import replace

from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from short_drama.agent.context.budget import (
    MIN_ASSISTANT_OUTPUT_TOKENS,
    estimate_input_tokens,
    input_limit,
)
from short_drama.agent.context.capabilities import context_profile, request_output_tokens
from short_drama.agent.core import ENGINE_VERSION
from short_drama.agent.core.access import LeaseLost
from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.gateway.langchain import build_chat_model
from short_drama.agent.resources.graph import GraphResources
from short_drama.agent.runtime.agent import (
    assistant_middleware,
    build_agent,
    delegation_middleware,
)
from short_drama.agent.runtime.checkpointer import MySQLCheckpointSaver
from short_drama.agent.runtime.context import RuntimeContext
from short_drama.agent.runtime.events import AgentEventAdapter
from short_drama.agent.runtime.lease import LeaseRenewalUnavailable, run_with_lease
from short_drama.agent.runtime.middleware import (
    ContextMiddleware,
    ExecutionMiddleware,
    TaskScopeMiddleware,
)
from short_drama.agent.runtime.model_ledger import RunModelLedger
from short_drama.agent.runtime.waiting import RuntimeQuestions
from short_drama.agent.sandbox.backend import ScopedBackend
from short_drama.agent.sandbox.workspace import SandboxWorkspaceService, cleanup_run
from short_drama.agent.tools.contracts import STANDARD_TOOL
from short_drama.agent.tools.langchain import create_langchain_tool
from short_drama.agent.tools.registry import get_spec
from short_drama.ai.prompts.loader import load_prompt
from short_drama.core.exceptions import BusinessError
from short_drama.service.ai_config.management.assistant_models import model_credentials
from short_drama.service.assistant.execution.graph import AgentGraphService
from short_drama.service.assistant.execution.run import AgentRunService
from short_drama.service.assistant.execution.scope import AgentExecutionScopeService
from short_drama.service.assistant.execution.waiting import GenerationWaitService

logger = logging.getLogger(__name__)
_TITLE_MAX_LENGTH = 12


def conversation_title(value: str, fallback: str) -> str:
    title = " ".join(value.split()).strip(" \"'`“”‘’#*")
    title = title[:_TITLE_MAX_LENGTH].rstrip(" .。!！?？,，;；:：")
    return title or fallback


def title_fallback(value: str) -> str:
    return conversation_title(value, "新对话")


async def title_response(model, snapshot, prompt, *, timeout_seconds):
    output = request_output_tokens(snapshot, "conversation_title")
    async with asyncio.timeout(timeout_seconds):
        while True:
            try:
                return await model.ainvoke(
                    [HumanMessage(content=prompt)],
                    config={"metadata": {"lc_source": "conversation_title"}},
                    agent_output_tokens=output,
                )
            except AgentGatewayError as error:
                expanded = request_output_tokens(snapshot, "conversation_title", output * 4)
                if error.code != "agent_response_truncated" or expanded <= output:
                    raise
                output = expanded


def recoverable_persistence_error(error: Exception) -> bool:
    # 仅连接/锁等暂态故障可继续同一检查点；SQL契约错误和普通代码异常重跑仍会失败。
    return isinstance(error, (LeaseRenewalUnavailable, PoolTimeoutError)) or (
        isinstance(error, DBAPIError)
        and (
            error.connection_invalidated
            or bool(error.orig.args)
            and error.orig.args[0] in {1040, 1205, 1213, 2002, 2003, 2006, 2013}
        )
    )


async def stream_run(
    graph,
    *,
    claim,
    context,
    config,
    snapshot,
    initial_messages,
    waits=None,
    events=None,
    delivery_issues=None,
):
    resume_values = waits.resume_values(claim, snapshot) if waits is not None else {}
    if snapshot is not None and snapshot.interrupts and not resume_values:
        return snapshot
    graph_input = (
        {
            "messages": [
                HumanMessage(
                    content=(
                        "服务端读回发现以下交付缺项。只补本轮获准的缺项，保留现有脚本/提示词和已经提交的内容；"
                        "只补已有对象的空字段或增加缺少的素材关联；同镜的原文与关联在一批保存。"
                        "不要新建对象、提交媒体任务或改清单。补完后如实回复。\n- "
                        + "\n- ".join(delivery_issues)
                    )
                )
            ],
        }
        if delivery_issues
        else {"messages": initial_messages}
        if snapshot is None or not snapshot.next and claim.pending_input
        else Command(resume=resume_values)
        if resume_values
        else None
    )
    async for event in graph.astream(
        graph_input,
        config,
        context=context,
        stream_mode=["messages", "updates", "custom"],
        subgraphs=True,
        durability="sync",
    ):
        if events is not None:
            await events.accept(event, claim)
    saved = await graph.aget_state(config, subgraphs=True)
    if waits is not None:
        await waits.bind_snapshot(saved, claim)
    return saved


class AgentRuntime:
    def __init__(self, factory, settings, *, transport=None, resolver_factory=None):
        self.factory, self.settings, self.transport = factory, settings, transport
        self.resolver_factory = resolver_factory

    def _service(self, method, *args, **kwargs):
        with self.factory() as session:
            return getattr(AgentRunService(session, self.settings, tool_lookup=get_spec), method)(
                *args, **kwargs
            )

    def execute(self, run_id: int, message_version: int) -> None:
        claim = self._service("claim", int(run_id), int(message_version))
        if claim is None:
            return
        try:
            asyncio.run(self._execute(claim))
        except LeaseLost:
            # 停止仍持本租约；真正丢租约时 finish 不会覆盖新 Worker。
            self._service("finish", claim, status="cancelled")
        except ModelCallLimitExceededError:
            self._service(
                "finish", claim, status="failed", error={"code": "agent_budget_exhausted"}
            )
        except (AgentGatewayError, BusinessError) as error:
            facts = getattr(error, "context_budget", None)
            self._service(
                "finish",
                claim,
                status="failed",
                error={
                    "code": error.code,
                    **(
                        {"accepted_unknown": True}
                        if getattr(error, "accepted_unknown", False)
                        else {}
                    ),
                    **({"context_budget": facts} if facts is not None else {}),
                },
            )
        except Exception as error:
            if recoverable_persistence_error(error):
                logger.exception("agent_graph_interrupted", extra={"run_id": claim.run_id})
                raise RuntimeError("Agent graph interrupted; durable recovery required") from None
            logger.exception("agent_graph_failed", extra={"run_id": claim.run_id})
            self._service("finish", claim, status="failed", error={"code": "agent_execution_error"})
        finally:
            cleanup_run(self.factory, self.settings, claim.run_id)

    def _revision_input(self, claim):
        from short_drama.agent.core.access import lock_run
        from short_drama.agent.core.fence import owns_execution
        from short_drama.agent.task.discussion import prepare_revision

        with self.factory.begin() as session:
            _project, conversation, run = lock_run(session, claim.run_id)
            if not owns_execution(run, claim.fence):
                raise LeaseLost()
            return prepare_revision(session, conversation, run)

    async def _execute(self, claim):
        graph_service = AgentGraphService(
            self.factory,
            owner_id=claim.owner_id,
            task_id=claim.task_id,
            run_id=claim.run_id,
            version=ENGINE_VERSION,
            fence=claim.fence,
        )
        saver = MySQLCheckpointSaver(graph_service)
        context = RuntimeContext(
            owner_id=claim.owner_id,
            task_id=claim.task_id,
            run_id=claim.run_id,
            root_scope_id=claim.scope_id,
            fence=claim.fence,
            factory=self.factory,
            settings=self.settings,
            root_tool_lookup=get_spec,
            scopes=AgentExecutionScopeService(graph_service),
            root_tool_names=claim.tool_names,
            subtask_slots=asyncio.Semaphore(
                claim.snapshot["assistant_settings"]["subagent_max_concurrency"]
            ),
        )
        context = replace(
            context, waits=GenerationWaitService(context), questions=RuntimeQuestions(context)
        )
        context = replace(context, sandbox=SandboxWorkspaceService(context))
        events = AgentEventAdapter(context)
        context = replace(context, events=events)
        await asyncio.to_thread(events.recover)
        resources = GraphResources(context, claim.snapshot, self.resolver_factory)
        callbacks = RunModelLedger(context).callbacks(
            hydrate=resources.hydrate,
            project_input=resources.project_input,
            input_scope=resources.input_scope,
        )
        model = build_chat_model(
            claim.snapshot,
            model_credentials(claim.snapshot, self.settings.encryption_key),
            callbacks=callbacks,
            transport=self.transport,
        )
        descriptions = claim.snapshot["assistant_settings"]["tool_descriptions"]
        tools = [
            create_langchain_tool(
                get_spec(name, standard=STANDARD_TOOL in claim.tool_names),
                description=descriptions[name],
            )
            for name in claim.tool_names
            if name != "task"
        ]
        initial_messages = []
        system_prompt = claim.snapshot["assistant_settings"]["system_prompt"]
        if claim.discussion_revision:
            values = await asyncio.to_thread(self._revision_input, claim)
            prompt = values["user_prompt"]
            initial_messages = [
                HumanMessage(content=prompt["content"] if isinstance(prompt, dict) else prompt)
            ]
            system_prompt += "\n" + values["instructions"]
            tools = []
            middleware = [
                ExecutionMiddleware(resources),
                ModelCallLimitMiddleware(run_limit=1, exit_behavior="error"),
            ]
        else:
            middleware = [ExecutionMiddleware(resources)]
            delegation, model_tools = None, tools
            if "task" in claim.tool_names:
                child_tools = [tool for tool in tools if get_spec(tool.name).child_allowed]
                child_middleware = assistant_middleware(
                    model=model, tools=child_tools, snapshot=claim.snapshot
                )
                child_middleware[0] = ContextMiddleware(child=True)
                delegation = delegation_middleware(
                    model=model,
                    child_tools=child_tools,
                    child_middleware=[
                        ExecutionMiddleware(resources, child=True),
                        *child_middleware,
                    ],
                    backend=ScopedBackend(),
                    system_prompt=system_prompt,
                    task_description=descriptions["task"],
                )
                middleware.append(TaskScopeMiddleware())
                model_tools = [*tools, *delegation.tools]
            middleware.extend(
                assistant_middleware(model=model, tools=model_tools, snapshot=claim.snapshot)
            )
            if delegation is not None:
                middleware.append(delegation)
        # 图步数不再把累计模型计量变成任务截断条件；停止和无进展由各自边界处理。
        config = {**saver._config(), "recursion_limit": sys.maxsize}

        async def generate_title(*, fallback_only=False):
            fallback = title_fallback(claim.title_input)
            title = fallback
            window = context_profile(claim.snapshot)["context_window_tokens"]
            if (
                not fallback_only
                and not claim.title_attempted
                and request_output_tokens(claim.snapshot, "assistant")
                >= MIN_ASSISTANT_OUTPUT_TOKENS
                and estimate_input_tokens({"content": claim.title_input})
                <= input_limit(MIN_ASSISTANT_OUTPUT_TOKENS, context_window=window)
            ):
                try:
                    title_callbacks = replace(
                        callbacks,
                        stream=False,
                        max_output_tokens=request_output_tokens(
                            claim.snapshot, "conversation_title"
                        ),
                        timeout_seconds=min(callbacks.timeout_seconds, 10),
                        on_model_content=None,
                        on_text_delta=None,
                    )
                    title_model = build_chat_model(
                        claim.snapshot,
                        model_credentials(claim.snapshot, self.settings.encryption_key),
                        callbacks=title_callbacks,
                        transport=self.transport,
                    )
                    title_request = (
                        load_prompt("assistant/conversation_title.md")
                        + "\n\n首条消息："
                        + json.dumps(claim.title_input[:4000], ensure_ascii=False)
                    )
                    response = await title_response(
                        title_model,
                        claim.snapshot,
                        title_request,
                        timeout_seconds=title_callbacks.timeout_seconds,
                    )
                    title = conversation_title(response.text, fallback)
                except Exception:
                    logger.exception(
                        "agent_conversation_title_generation_failed",
                        extra={"run_id": claim.run_id},
                    )
            try:
                await asyncio.to_thread(self._service, "save_generated_title", claim, title)
            except Exception:
                logger.exception(
                    "agent_conversation_title_save_failed",
                    extra={"run_id": claim.run_id},
                )

        title_task = None

        async def deliver():
            nonlocal title_task
            response = claim.creative_response if not claim.discussion_revision else None
            if claim.creative and not claim.discussion_revision:
                from short_drama.agent.runtime.creative import route_turn

                response = await route_turn(context, claim, callbacks, self.transport)
            if response:
                await asyncio.to_thread(
                    self._service,
                    "finish",
                    claim,
                    status="succeeded",
                    content=response,
                    direct_reply_revision=claim.input_revision,
                )
                if claim.title_input:
                    title_task = asyncio.create_task(generate_title(fallback_only=True))
                return
            title_task = asyncio.create_task(generate_title()) if claim.title_input else None
            graph = build_agent(
                model=model,
                tools=tools,
                middleware=middleware,
                checkpointer=saver,
                system_prompt=system_prompt,
            )
            snapshot = await graph.aget_state(config, subgraphs=True)
            if not snapshot.values:
                snapshot = None
            saved = (
                snapshot
                if snapshot is not None and not snapshot.next and not claim.pending_input
                else await stream_run(
                    graph,
                    claim=claim,
                    context=context,
                    config=config,
                    snapshot=snapshot,
                    initial_messages=initial_messages,
                    waits=context.waits,
                    events=events,
                )
            )
            from short_drama.service.assistant.execution.tools import AgentToolExecutionService

            while True:
                if saved.interrupts:
                    await asyncio.to_thread(
                        context.sandbox.release_for_wait, claim.run_id, fence=claim.fence
                    )
                    await asyncio.to_thread(self._service, "wait", claim)
                    return
                message = saved.values["messages"][-1]
                if (
                    not isinstance(message, AIMessage)
                    or message.tool_calls
                    or not message.text.strip()
                ):
                    raise AgentGatewayError("empty_agent_response")
                content, fragment_turn_ids = await asyncio.to_thread(
                    AgentToolExecutionService(context).model_output, saved.values, message
                )
                decision = await asyncio.to_thread(
                    self._service,
                    "finish",
                    claim,
                    status="succeeded",
                    content=content,
                    fragment_turn_ids=fragment_turn_ids,
                    model_call_id=message.response_metadata.get("protected_usage", {}).get(
                        "model_call_id"
                    ),
                    skill_activations=saved.values.get("skill_activations", []),
                )
                if not isinstance(decision, list):
                    return
                saved = await stream_run(
                    graph,
                    claim=claim,
                    context=context,
                    config=config,
                    snapshot=saved,
                    initial_messages=initial_messages,
                    waits=context.waits,
                    events=events,
                    delivery_issues=decision,
                )

        try:

            async def renew():
                return await asyncio.to_thread(self._service, "renew", claim)

            async def control():
                return await asyncio.to_thread(self._service, "execution_active", claim)

            await run_with_lease(
                deliver(),
                renew=renew,
                interval=max(0.1, self.settings.agent_lease_seconds / 3),
                lease_until=claim.lease_until,
                control=control,
                sandbox=context.sandbox,
            )
            if title_task:
                await title_task
        finally:
            if title_task and not title_task.done():
                title_task.cancel()
                await asyncio.gather(title_task, return_exceptions=True)
            context.sandbox.close()
            resources.close()
