"""Durable model/tool receipts; graph control remains entirely with LangChain."""

import json
from copy import deepcopy

from langchain.agents.middleware.types import ExtendedModelResponse, ModelResponse
from langchain_core.messages import RemoveMessage, ToolMessage, message_to_dict, messages_from_dict
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import Command
from sqlalchemy import select

from short_drama.agent.context.attachments import (
    available_attachment_ids,
    message_attachment_keys,
    text_attachment_keys,
)
from short_drama.agent.context.delegation import delegated_inputs_locked
from short_drama.agent.context.delegation_results import business_outputs_locked
from short_drama.agent.context.subjects import subject_memory_keys
from short_drama.agent.context.tool_results import project_tool_result
from short_drama.agent.core.access import LeaseLost, lock_run, may_decide
from short_drama.agent.core.events import append_event, initial_usage
from short_drama.agent.core.fence import owns_execution
from short_drama.agent.core.items import allocate_item_seq
from short_drama.agent.memory.sources import reply_source_references
from short_drama.agent.runtime.context import model_compaction
from short_drama.agent.runtime.events import operation_block_locked, text_parts_for_turn
from short_drama.agent.runtime.trace_content import display_safe
from short_drama.agent.task.events import task_event
from short_drama.agent.task.queries import task_for_run
from short_drama.agent.task.sources import READ_TOOLS, WRITE_TOOLS, result_source_ids
from short_drama.agent.task.state import apply_inputs_locked
from short_drama.agent.tools.contracts import TOOL_VERSION
from short_drama.agent.tools.presentation import label
from short_drama.core.exceptions import WorkflowError
from short_drama.core.time import utcnow
from short_drama.dao.assistant.execution.model_ledger import AgentModelLedgerDAO
from short_drama.dao.assistant.execution.run import AgentRunDAO
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.domain.assistant.execution.scope import AgentExecutionScope
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.utils.json_digest import digest
from short_drama.utils.snowflake import next_id


def _tool_attachment_keys(task, name, result):
    if (task.execution_target or {}).get("mode") != "standard":
        return set()
    if name == "runtime__read_resource":
        refs = (
            [result["resource_ref"]] if "resource_ref" in result else result.get("text_files", [])
        )
        return text_attachment_keys({ref["ref_id"]: ref for ref in refs})
    if name in {"runtime__read_conversation_history", "runtime__read_operation_receipt"}:
        return set(result.get("attachment_source_keys", []))
    return set()


class AgentToolExecutionService:
    def __init__(self, context):
        self.context = context

    def _bound(self, session, *, admission=True):
        rows = lock_run(session, self.context.run_id)
        if rows is None:
            raise LeaseLost()
        project, conversation, run = rows
        if not run.lease_token or not owns_execution(run, self.context.fence):
            raise LeaseLost()
        task = task_for_run(session, run)
        if admission and (
            run.cancel_requested
            or task.control_state == "stop_pending"
            or not may_decide(session, project, conversation, run)
        ):
            raise LeaseLost()
        return conversation, task, run

    def model_input(self, state, execution_identity):
        # 来源撤回可能恢复相同消息；回执只用于同一公开图任务的崩溃恢复。
        signature = digest(
            {
                "execution_identity": execution_identity,
                "messages": [message_to_dict(item) for item in state["messages"]],
            }
        )
        with self.context.factory.begin() as session:
            conversation, task, run = self._bound(session)
            # ContextMiddleware 的更新已写检查点，产品水位现在才可前移。
            apply_inputs_locked(
                session,
                conversation,
                task,
                run,
                through_revision=state.get("applied_input_revision", 0),
            )
            file_ids = {
                key.removeprefix("attachment:")
                for key in message_attachment_keys(state["messages"])
            }
            if file_ids and (
                state.get("memory_epoch", 0) != run.checkpoint.get("memory_epoch", 0)
                or not file_ids.issubset(available_attachment_ids(session, conversation, file_ids))
            ):
                return None, None
            turn = AgentRunDAO(session).model_result(run.id, self.context.scope_id, signature)
            if turn is None:
                return signature, None
            message = messages_from_dict([turn.response["graph_message"]])[0]
            compacted = turn.response.get("graph_compaction")
            if compacted:
                return signature, ExtendedModelResponse(
                    model_response=ModelResponse(result=[message]),
                    command=Command(
                        update={
                            "messages": [
                                RemoveMessage(id=REMOVE_ALL_MESSAGES),
                                *messages_from_dict(compacted),
                                message,
                            ]
                        }
                    ),
                )
            return signature, message

    def pending_input(self, state):
        if self.context.scope_id != self.context.root_scope_id:
            return False
        with self.context.factory.begin() as session:
            _conversation, task, _run = self._bound(session)
            return task.input_revision > state.get("applied_input_revision", 0)

    def model_result(self, signature, message):
        from short_drama.service.assistant.execution.delivery import current_delivery

        with self.context.factory.begin() as session:
            conversation, task, run = self._bound(session)
            call_id = message.response_metadata.get("protected_usage", {}).get("model_call_id")
            turn = AgentModelLedgerDAO(session, run.id).call(call_id)
            if (
                turn is None
                or turn.scope_id != self.context.scope_id
                or turn.usage["source"] != "assistant"
            ):
                raise WorkflowError("agent_response_not_durable", "模型回执尚未持久保存", 500)
            turn.response = {
                **(turn.response or {}),
                "graph_input_hash": signature,
                "graph_message": message_to_dict(message),
                **(
                    {"graph_compaction": [message_to_dict(item) for item in model_compaction.get()]}
                    if model_compaction.get()
                    else {}
                ),
                "applied": True,
            }
            if (
                self.context.scope_id == self.context.root_scope_id
                and message.text.strip()
                and message.tool_calls
                and (run.checkpoint.get("discussion_revision") or not current_delivery(task))
            ):
                from short_drama.domain.assistant.conversations.models import AgentMessage

                narration = AgentMessage(
                    id=next_id(),
                    conversation_id=conversation.id,
                    task_id=run.task_id,
                    seq=conversation.next_message_seq,
                    item_seq=allocate_item_seq(conversation),
                    role="assistant",
                    kind="narration",
                    content=display_safe(message.text),
                    references=reply_source_references(
                        task, turn.response["graph_message"]["data"]
                    ),
                    artifacts=[],
                    created_at=utcnow(),
                )
                conversation.next_message_seq += 1
                session.add(narration)
                append_event(
                    session,
                    conversation,
                    "message.created",
                    {
                        "id": str(narration.id),
                        "run_id": str(run.id),
                        "seq": narration.seq,
                        "item_seq": narration.item_seq,
                        "kind": "narration",
                        "role": "assistant",
                        "content": narration.content,
                        "text_parts": text_parts_for_turn(
                            session, conversation, run, turn.id, narration.content
                        ),
                    },
                    run_id=run.id,
                )
            now = utcnow()
            for index, call in enumerate(message.tool_calls, 1):
                session.add(
                    AgentToolCall(
                        id=next_id(),
                        run_id=run.id,
                        scope_id=self.context.scope_id,
                        turn_id=turn.id,
                        call_index=index,
                        provider_call_id=call["id"],
                        tool_name=call["name"],
                        arguments={"parsed": call["args"]},
                        arguments_hash=digest(call["args"]),
                        idempotency_key=digest([run.id, self.context.scope_id, call["id"]]),
                        status="prepared",
                        created_at=now,
                        updated_at=now,
                    )
                )
            usage = {**initial_usage(), **run.usage}
            usage["tool_calls"] += len(message.tool_calls)
            run.usage, run.phase = usage, "tools" if message.tool_calls else "model"
            append_event(
                session,
                conversation,
                "decision.completed",
                {
                    "run_id": str(run.id),
                    "scope_id": str(self.context.scope_id),
                    "turn_id": str(turn.id),
                    "tool_count": len(message.tool_calls),
                },
                run_id=run.id,
            )

    def model_output(self, state, message):
        fragments = (state.get("output_recovery") or {}).get("fragments", [])
        if not fragments:
            return message.text, []
        with self.context.factory.begin() as session:
            self._bound(session)
            turns = AgentModelLedgerDAO(session, self.context.run_id).graph_fragments(
                self.context.scope_id, fragments
            )
            texts = {
                turn.usage["model_call_id"]: (
                    turn.id,
                    messages_from_dict([turn.response["graph_message"]])[0].text,
                )
                for turn in turns
            }
            if set(texts) != set(fragments):
                raise WorkflowError("agent_response_not_durable", "接续片段尚未持久保存", 500)
            return (
                "".join(texts[identifier][1] for identifier in fragments) + message.text,
                [texts[identifier][0] for identifier in fragments],
            )

    def start_tool(self, call, state):
        from short_drama.agent.tools.registry import get_spec

        with self.context.factory.begin() as session:
            conversation, task, run = self._bound(session)
            stored = AgentRunDAO(session).tool_call(run.id, self.context.scope_id, call["id"])
            if (
                stored is None
                or stored.tool_name != call["name"]
                or stored.arguments["parsed"] != call["args"]
            ):
                raise WorkflowError("assistant_tool_call_scope", "工具调用尚未由模型边界登记", 409)
            if call["name"] not in state.get("permitted_tool_names", []):
                error = {
                    "code": "unknown_tool",
                    "message": "当前范围没有此工具，请使用已提供定义或目录中的准确名称",
                    "details": {"available_tool_names": state.get("permitted_tool_names", [])},
                }
                message = ToolMessage(
                    content=json.dumps({"error": error}, ensure_ascii=False),
                    name=call["name"],
                    tool_call_id=call["id"],
                    status="error",
                )
                stored.status, stored.error, stored.updated_at = "rejected", error, utcnow()
                stored.result = {
                    "codec": "agent.graph-tool-result",
                    "message": message_to_dict(message),
                    "update": None,
                }
                return None, message
            operation = session.scalar(
                select(AgentOperation)
                .where(AgentOperation.tool_call_id == stored.id)
                .with_for_update()
            )
            if operation is not None:
                operation.execution_epoch = run.message_version
                needs_interrupt = (operation.wait_state or {}).get("requires_interrupt") and not (
                    operation.wait_state or {}
                ).get("consumed")
                return operation.id, self._replay(
                    stored.result,
                    operation_id=operation.id,
                    tool_name=operation.tool_name,
                    snapshot=run.config_snapshot,
                    wait_state=operation.wait_state,
                ) if operation.finished_at and not needs_interrupt else None
            operation = AgentOperation(
                id=next_id(),
                task_id=task.id,
                run_id=run.id,
                scope_id=self.context.scope_id,
                tool_call_id=stored.id,
                tool_name=stored.tool_name,
                item_seq=allocate_item_seq(conversation),
                tool_version=TOOL_VERSION,
                plan_revision=task.plan_revision,
                input_revision=state.get("applied_input_revision", task.applied_input_revision),
                payload_hash=digest(call["args"]),
                arguments=deepcopy(call["args"]),
                status="running",
                phase="tool_running",
                row_version=1,
                execution_epoch=run.message_version,
                result_refs=[],
                changes=[],
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add(operation)
            delegated = delegated_inputs_locked(session, run.id, self.context.scope_id)
            snapshot = (
                delegated.get("context_snapshot")
                if delegated is not None
                else task.context_snapshot
            )
            stored.result = {
                "source_context": {
                    "memory_epoch": state.get("memory_epoch", 0),
                    "permitted_tool_names": sorted(
                        set(state.get("permitted_tool_names", []))
                        & set(self.context.permitted_tool_names)
                    ),
                    "subject_keys": sorted(
                        subject_memory_keys(snapshot) | message_attachment_keys(state["messages"])
                    ),
                    **{
                        key: sorted(
                            {
                                identifier
                                for message in state.get("messages", [])
                                for identifier in message.additional_kwargs.get(key, [])
                            }
                        )
                        for key in ("source_message_ids", "skill_activation_ids")
                    },
                }
            }
            stored.status, stored.updated_at = "running", utcnow()
            task.phase, task.row_version = "tool_running", task.row_version + 1
            session.flush()
            operation_block_locked(
                session,
                conversation,
                run,
                operation,
                spec=self.context.tool_lookup(stored.tool_name),
                state={"task": task, "state": state},
            )
            task_event(
                session,
                conversation,
                task,
                "step.started",
                run=run,
                call_id=str(stored.id),
                operation_id=str(operation.id),
                tool_name=stored.tool_name,
                turn_id=str(stored.turn_id),
                scope_id=str(operation.scope_id),
                item_seq=operation.item_seq,
                trace_visibility=get_spec(stored.tool_name).trace_visibility,
                label=label(stored.tool_name),
                phase=operation.phase,
                trace_version=str(operation.row_version),
            )
            return operation.id, None

    def finish_tool(self, operation_id, output):
        from short_drama.agent.tools.registry import get_spec

        message = (
            next(item for item in output.update["messages"] if isinstance(item, ToolMessage))
            if isinstance(output, Command)
            else output
        )
        try:
            result = json.loads(message.content)
        except (ValueError, TypeError):
            result = {"content": message.content}
        if not isinstance(result, dict):
            result = {"value": result}
        if message.status == "error" and not result.get("error"):
            result = {
                "error": {
                    "code": "tool_execution_failed",
                    "message": "这一步未完成。核对工具契约与已保存结果后，只处理未完成的部分。",
                }
            }
            message.content = json.dumps(result, ensure_ascii=False)
        with self.context.factory.begin() as session:
            conversation, task, run = self._bound(session, admission=False)
            operation = session.get(AgentOperation, operation_id)
            stored = session.get(AgentToolCall, operation.tool_call_id)
            if operation.tool_name == "task" and message.status != "error":
                child = session.scalar(
                    select(AgentExecutionScope).where(
                        AgentExecutionScope.run_id == run.id,
                        AgentExecutionScope.parent_tool_call_id == stored.id,
                    )
                )
                if child is not None:
                    business = business_outputs_locked(session, run.id, child.id)
                    references = [
                        reference
                        for refs in session.scalars(
                            select(AgentOperation.result_refs).where(
                                AgentOperation.run_id == run.id,
                                AgentOperation.scope_id == child.id,
                                AgentOperation.status == "succeeded",
                            )
                        )
                        for reference in refs
                        if reference.get("source") in {"sandbox_artifact", "sandbox_log"}
                    ]
                    references += [
                        reference for saved in business for reference in saved.result_refs
                    ]
                    result = {
                        "content": message.content,
                        "scope_id": str(child.id),
                        "result_refs": references,
                        "business_receipts": [
                            {"operation_id": str(saved.id), "tool_name": saved.tool_name}
                            for saved in business
                        ],
                    }
                    message.content = json.dumps(result, ensure_ascii=False)
                    message.name = "task"
            if operation.wait_state:
                message.additional_kwargs = {
                    **message.additional_kwargs,
                    "wait_operation_id": str(operation.id),
                }
            if operation.tool_name in READ_TOOLS | WRITE_TOOLS:
                message.content = json.dumps(
                    {**result, "receipt_operation_id": str(operation.id)}, ensure_ascii=False
                )
            operation.status = (
                "failed" if message.status == "error" or result.get("error") else "succeeded"
            )
            operation.error = result.get("error")
            operation.result = {
                **{
                    key: value
                    for key, value in (operation.result or {}).items()
                    if key.startswith("_display") or key == "_trace_bindings"
                },
                **(
                    {"delegation_inputs": operation.result["delegation_inputs"]}
                    if operation.tool_name == "task"
                    and (operation.result or {}).get("delegation_inputs")
                    else {}
                ),
                **result,
                "receipt_operation_id": str(operation.id),
            }
            operation.result_refs = result.get("result_refs", operation.result_refs)
            operation.phase = "terminal"
            operation.finished_at = operation.updated_at = utcnow()
            operation.row_version += 1
            stored.status, stored.error, stored.updated_at = (
                operation.status,
                operation.error,
                utcnow(),
            )
            source_context = (stored.result or {}).get("source_context")
            if operation.tool_name == "runtime__record_task_observation" and not operation.error:
                source = session.get(AgentOperation, int(operation.arguments["operation_id"]))
                source_context = session.get(AgentToolCall, source.tool_call_id).result[
                    "source_context"
                ]
            if source_context is not None:
                source_context = {
                    **source_context,
                    "subject_keys": sorted(
                        set(source_context["subject_keys"])
                        | _tool_attachment_keys(task, operation.tool_name, result)
                    ),
                    "source_message_ids": sorted(
                        set(
                            source_context.get("source_message_ids", [])
                            + result_source_ids(result)
                            + message.additional_kwargs.get("source_message_ids", [])
                        )
                    ),
                    "skill_activation_ids": sorted(
                        set(
                            source_context.get("skill_activation_ids", [])
                            + result.get("skill_activation_ids", [])
                            + message.additional_kwargs.get("skill_activation_ids", [])
                            + ([result["activation_id"]] if result.get("activation_id") else [])
                        )
                    ),
                }
                message.additional_kwargs = {
                    **message.additional_kwargs,
                    **{
                        key: source_context[key]
                        for key in ("subject_keys", "source_message_ids", "skill_activation_ids")
                    },
                }
            stored.result = {
                "codec": "agent.graph-tool-result",
                **({"source_context": source_context} if source_context is not None else {}),
                "message": message_to_dict(message),
                "update": {
                    key: deepcopy(value)
                    for key, value in output.update.items()
                    if key != "messages"
                }
                if isinstance(output, Command)
                else None,
            }
            task.phase, task.row_version = "deciding", task.row_version + 1
            operation_block_locked(
                session,
                conversation,
                run,
                operation,
                spec=self.context.tool_lookup(stored.tool_name),
            )
            task_event(
                session,
                conversation,
                task,
                "step.finished",
                run=run,
                call_id=str(stored.id),
                operation_id=str(operation.id),
                tool_name=stored.tool_name,
                turn_id=str(stored.turn_id),
                scope_id=str(operation.scope_id),
                item_seq=operation.item_seq,
                trace_visibility=get_spec(stored.tool_name).trace_visibility,
                label=label(stored.tool_name),
                phase="terminal",
                outcome=operation.status,
                trace_version=str(operation.row_version),
                result_refs=operation.result_refs,
                workbench_change=operation.result.get("workbench_change"),
                error=operation.error,
            )
            snapshot, wait_state = run.config_snapshot, operation.wait_state
            tool_name = operation.tool_name
        # 原始正文已提交；图只接收投影，重放也从同一原始回执生成。
        return project_tool_result(
            output,
            operation_id=operation_id,
            tool_name=tool_name,
            snapshot=snapshot,
            wait_state=wait_state,
        )

    @staticmethod
    def _replay(saved, *, operation_id, tool_name, snapshot, wait_state):
        message = messages_from_dict([saved["message"]])[0]
        output = (
            Command(update={**saved["update"], "messages": [message]})
            if saved["update"] is not None
            else message
        )
        return project_tool_result(
            output,
            operation_id=operation_id,
            tool_name=tool_name,
            snapshot=snapshot,
            wait_state=wait_state,
        )
