"""Freeze media references at the tool boundary; hydrate only the next request's tool group."""

import asyncio
import json
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import ValidationError

from short_drama.agent.context.business_scope import assistant_invocation_locked
from short_drama.agent.context.capabilities import request_output_tokens
from short_drama.agent.gateway.inputs import select_protocol
from short_drama.agent.gateway.requests import native_model, project_request
from short_drama.agent.resources.catalog import attachments_locked
from short_drama.agent.resources.contracts import HydrationIntent, ResourceRef
from short_drama.agent.resources.resolver import (
    MAX_HYDRATED_BYTES,
    HydratedResource,
    ResourceResolver,
    image_block,
    request_template,
)
from short_drama.agent.skill.contracts import ReadSkillResource
from short_drama.agent.skill.runtime import resource_manifest_locked
from short_drama.agent.tools.runtime import execution_locked
from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.schemas.assistant.operations.image import ReadImageContent
from short_drama.service.assistant.operations.image import authorized_business_image_locked


class GraphResources:
    def __init__(self, context, snapshot, resolver_factory):
        self.context, self.protocol = context, select_protocol(snapshot)
        self.snapshot = snapshot
        self._projection_models = {}
        self.resolver_factory = resolver_factory
        self.model_state = ContextVar("resource_model_state", default=None)
        self.model_group = ContextVar("resource_model_group", default=None)
        self._resolver, self._storage = None, None
        self._resolver_lock = threading.Lock()

    def resolver(self):
        if self._resolver is None:
            with self._resolver_lock:
                if self._resolver is None:
                    if self.resolver_factory is not None:
                        self._resolver = self.resolver_factory()
                    else:
                        from short_drama.service.media.files.storage import StorageService
                        from short_drama.storage.minio import MinioStorage

                        self._storage = MinioStorage(self.context.settings)
                        self._resolver = ResourceResolver(
                            StorageService(self._storage, self.context.settings),
                            self.context.settings,
                        )
        return self._resolver

    def close(self):
        if self._storage is not None:
            self._storage.close()

    def prepare_result(self, operation_id, output):
        message = output.update["messages"][0] if isinstance(output, Command) else output
        try:
            result = json.loads(message.content)
        except (ValueError, TypeError):
            return output
        if not isinstance(result, dict) or result.get("error"):
            return output
        intent = result.get("hydration_intent")
        if not intent and not result.get("image_ref"):
            return output
        try:
            with self.context.locked_session() as session:
                operation = session.get(AgentOperation, operation_id)
                call = session.get(AgentToolCall, operation.tool_call_id)
                conversation, task, run, operation = execution_locked(
                    session, self.context, call.provider_call_id
                )
                if not intent:
                    values = ReadImageContent.model_validate(operation.arguments)
                    identity = assistant_invocation_locked(
                        session, conversation, task, run, operation
                    )
                    media = authorized_business_image_locked(session, identity, values)
                    intent = HydrationIntent(
                        resource=ResourceRef.model_validate(
                            {**result["image_ref"], "uri": media.storage_locator}
                        ),
                        purpose=values.purpose,
                        detail=values.detail,
                        crop=values.crop,
                        tool_call_id=call.provider_call_id,
                        invocation_id=f"turn:{call.turn_id}",
                    )
                else:
                    intent = HydrationIntent.model_validate(intent).model_copy(
                        update={"invocation_id": f"turn:{call.turn_id}"}
                    )
            views = self.resolver().freeze(intent)
            result["hydration_intents"] = [item.model_dump(mode="json") for item in views]
        except (BusinessError, ValidationError) as error:
            result.update(
                pixels_delivered=False,
                error={
                    "code": error.code
                    if isinstance(error, BusinessError)
                    else "invalid_tool_arguments",
                    "message": error.message if isinstance(error, BusinessError) else str(error),
                    "details": getattr(error, "details", {}),
                },
            )
            message.status = "error"
        message.content = json.dumps(result, ensure_ascii=False)
        return output

    async def hydrate(self, messages):
        return await asyncio.to_thread(self._hydrate, messages)

    @contextmanager
    def input_scope(self, messages):
        # 候选摘要可删掉最新AI；本次计量与真正水合仍沿完整请求的稳定消息身份。
        token = self.model_group.set(self._current_group(messages))
        try:
            yield
        finally:
            self.model_group.reset(token)

    def project_input(
        self,
        messages,
        *,
        tools=(),
        settings=None,
        source="assistant",
        output_tokens=None,
        stream=False,
    ):
        projected, resources, tool_results = self._hydrate(messages, references_only=True)
        amount = request_output_tokens(
            self.snapshot, source, (settings or {}).get("agent_output_tokens", output_tokens)
        )
        if amount not in self._projection_models:
            self._projection_models[amount] = native_model(self.snapshot, output_tokens=amount)
        payload = project_request(
            self.snapshot,
            projected,
            tools=tools,
            settings=settings,
            source=source,
            output_tokens=output_tokens,
            stream=stream,
            model=self._projection_models[amount],
        )
        return request_template(payload, resources, tool_results)

    def _current_group(self, messages):
        latest = next(
            (
                index
                for index in range(len(messages) - 1, -1, -1)
                if isinstance(messages[index], AIMessage)
                and messages[index].additional_kwargs.get("task_context_kind") != "working_notes"
            ),
            -1,
        )
        return frozenset(
            (message.id, message.tool_call_id)
            for message in messages[latest + 1 :]
            if isinstance(message, ToolMessage)
        )

    def _hydrate(self, messages, *, references_only=False):
        messages = deepcopy(messages)
        group = self.model_group.get()
        if group is None:
            group = self._current_group(messages)
        resources, delivered, media = [], [], []
        media_bytes = 0
        for message in messages:
            if not isinstance(message, ToolMessage) and media:
                delivered.extend(media)
                media = []
            delivered.append(message)
            if (
                not isinstance(message, ToolMessage)
                or (message.id, message.tool_call_id) not in group
                or not isinstance(message.content, str)
            ):
                continue
            try:
                result = json.loads(message.content)
            except ValueError:
                continue
            if not isinstance(result, dict) or not result.get("hydration_intents"):
                continue
            intents = [
                HydrationIntent.model_validate(value) for value in result["hydration_intents"]
            ]
            requested_bytes = sum(intent.resource.metadata["byte_size"] for intent in intents)
            if media_bytes + requested_bytes > MAX_HYDRATED_BYTES:
                result.update(
                    pixels_delivered=False,
                    error={
                        "code": "agent_resource_too_large",
                        "message": "本次媒体总量超过 4 MiB，请分批读取或降低图片细节级别后重试",
                        "details": {
                            "requested_bytes": requested_bytes,
                            "remaining_bytes": MAX_HYDRATED_BYTES - media_bytes,
                        },
                    },
                )
                message.content = json.dumps(result, ensure_ascii=False)
                message.status = "error"
                continue
            media_bytes += requested_bytes
            if references_only:
                # 仅计量已冻结引用；真正发送仍须实时验权并校验存储字节。
                hydrated = [
                    HydratedResource(
                        intent.resource,
                        intent.resource.uri,
                        intent.resource.metadata["mime_type"],
                        "tool_result",
                        "ephemeral",
                    )
                    for intent in intents
                ]
            else:
                self._authorize(message, result)
                hydrated = [
                    self.resolver().hydrate(intent, protocol=self.protocol) for intent in intents
                ]
            resources.extend(hydrated)
            blocks = [image_block(item, self.protocol) for item in hydrated]
            if self.protocol in {"claude_messages.v1", "openai_responses.v1"}:
                message.content = [{"type": "text", "text": message.content}, *blocks]
            else:
                # Chat media uses the user channel, after every result in this tool group.
                media.append(
                    HumanMessage(
                        content=[
                            {"type": "text", "text": f"工具 {message.tool_call_id} 请求的媒体："},
                            *blocks,
                        ]
                    )
                )
        return [*delivered, *media], resources, {}

    def _authorize(self, message, result):
        with self.context.locked_session() as session:
            conversation, task, run, operation = execution_locked(
                session, self.context, message.tool_call_id
            )
            if message.name == "workbench__read_image_content":
                values = ReadImageContent.model_validate(operation.arguments)
                identity = assistant_invocation_locked(session, conversation, task, run, operation)
                authorized_business_image_locked(session, identity, values)
            elif message.name == "runtime__read_skill_resource":
                resource_manifest_locked(
                    session,
                    conversation,
                    task,
                    operation,
                    ReadSkillResource.model_validate(operation.arguments),
                    state=self.model_state.get(),
                )
            elif result["resource_ref"]["ref_id"] not in attachments_locked(
                session, conversation, task
            ):
                raise WorkflowError("agent_resource_unavailable", "资料已不在当前任务范围", 409)
