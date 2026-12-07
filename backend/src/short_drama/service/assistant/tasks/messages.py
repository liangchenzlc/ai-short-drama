from sqlalchemy import select

from short_drama.agent.core import ENGINE_VERSION
from short_drama.agent.core.access import model_unchanged
from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.task.events import task_event
from short_drama.agent.task.state import (
    close_unstarted_calls,
    new_attempt_locked,
    read_task,
)
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.assistant.tasks.task import AgentTaskDAO
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.tasks.task import (
    AgentOperation,
    AgentTask,
)
from short_drama.schemas.assistant.tasks.task import (
    AssistantTaskMessage,
    TaskMessageAccepted,
)
from short_drama.service.ai_config.management.assistant_models import (
    AgentModelService,
    model_snapshot,
)
from short_drama.service.assistant.context.attachment import attachment_key
from short_drama.service.assistant.execution.run import read_run
from short_drama.service.assistant.tasks.base import TaskServiceBase
from short_drama.service.base import utcnow
from short_drama.utils.json_digest import digest
from short_drama.utils.snowflake import next_id


class TaskMessageOperations(TaskServiceBase):
    def task_message_receipt(self, identifier, idempotency_key):
        conversation = self._conversation(identifier)
        message = self.session.scalar(
            select(AgentMessage).where(
                AgentMessage.conversation_id == conversation.id,
                AgentMessage.idempotency_key == attachment_key(idempotency_key),
                AgentMessage.role == "user",
                AgentMessage.task_id.is_not(None),
            )
        )
        if message is None:
            return None
        return self._message_read(
            message, self._message_event_metadata([message]).get(str(message.id))
        )

    def send_task_message(self, identifier, payload, idempotency_key):
        inputs = AssistantTaskMessage.model_validate(self._payload(AssistantTaskMessage, payload))
        # 会话行锁已保护同一会话的写入；不要为未命中的任务锁住其他会话的插入。
        with self._transaction(isolation_level="READ COMMITTED"):
            return self.send_task_message_locked(
                self._writable(identifier), inputs, idempotency_key
            )

    def select_task_model(self, identifier=None, *, lock=True):
        from short_drama.agent.gateway.inputs import select_protocol

        model = AgentModelService(self.session, self.settings).select_model(identifier, lock=lock)
        snapshot = model_snapshot(model)
        try:
            select_protocol(snapshot)
        except AgentGatewayError:
            raise WorkflowError(
                "unsupported_assistant_protocol", "此模型协议不支持创作助手", 422
            ) from None
        return model.id, snapshot

    def send_task_message_locked(self, conversation, inputs, idempotency_key, *, decision=None):
        key, request_hash = attachment_key(idempotency_key), digest(inputs.model_dump(mode="json"))
        dao = AgentTaskDAO(self.session)
        existing = self.session.scalar(
            select(AgentMessage)
            .where(
                AgentMessage.conversation_id == conversation.id,
                AgentMessage.idempotency_key == key,
            )
            .with_for_update()
        )
        if existing is not None:
            if existing.request_hash != request_hash or existing.task_id is None:
                raise Conflict("此请求身份已经用于其他消息")
            task = dao.task(existing.task_id, lock=True)
            run = dao.latest_run(task.id)
            return self._accepted(conversation, task, run, existing)
        if inputs.task_id is not None:
            task = dao.task(inputs.task_id, conversation_id=conversation.id, lock=True)
            if task is None:
                raise NotFound("任务不存在或不属于此对话")
            if task.status == "succeeded" and not task.effective_state.get("director"):
                raise WorkflowError("assistant_task_finished", "此任务已完成，请发起新任务", 409)
        else:
            task = None if inputs.new_task else dao.selected_task(conversation.id)
        inputs = self._project_inputs(conversation, task, inputs)
        from short_drama.service.assistant.tasks.director import validate_director_message

        inputs, director_targets = validate_director_message(
            self.session, conversation, task, inputs
        )
        previous = dao.latest_run(task.id) if task else None
        continuing = (
            previous is not None
            and task.effective_state.get("engine") == ENGINE_VERSION
            and (
                task.status in {"stopped", "paused_error", "paused_budget"}
                or task.status == "succeeded"
                and task.effective_state.get("director")
            )
        )
        if task is None:
            model_id, snapshot = decision or self.select_task_model(inputs.model_config_id)
            inherited_skills = (
                self._inherit_conversation_skills_locked(conversation, inputs.execution_target)
                if "skills" not in inputs.model_fields_set and not inputs.new_task
                else []
            )
            now = utcnow()
            task = AgentTask(
                id=next_id(),
                conversation_id=conversation.id,
                goal=inputs.content,
                status="queued",
                phase="at_boundary",
                row_version=1,
                plan_revision=1,
                plan={"steps": []},
                input_revision=0,
                applied_input_revision=0,
                control_seq=0,
                applied_control_seq=0,
                control_state="none",
                execution_target=inputs.execution_target.model_dump(mode="json", exclude_none=True)
                if inputs.execution_target
                else None,
                context_snapshot=None,
                selected_skills=inherited_skills,
                effective_state={
                    "engine": ENGINE_VERSION,
                    **({"director": True, "director_exclusive": True} if inputs.director else {}),
                    "agent_policy": {"stop": "boundary.v1"},
                    "standard_workspace_scope": bool(
                        inputs.execution_target
                        and inputs.execution_target.mode == "standard"
                        and not (inputs.subject_selection and inputs.subject_selection.subjects)
                    ),
                },
                media_usage={},
                created_at=now,
                updated_at=now,
            )
            self.session.add(task)
            self.session.flush()
        else:
            model_id, snapshot = None, previous.config_snapshot
            if previous.checkpoint.get("discussion_revision"):
                raise WorkflowError(
                    "assistant_discussion_readonly",
                    "历史重答只处理原讨论，请使用独立新任务发送新要求",
                    409,
                )
            if (
                inputs.model_config_id is not None
                and inputs.model_config_id != previous.model_config_id
                and not continuing
            ):
                raise WorkflowError(
                    "assistant_model_frozen", "当前任务使用已固定的模型，请新建任务切换", 409
                )
        if previous is not None and task.control_state == "stop_pending":
            raise WorkflowError(
                "assistant_task_stopping", "正在停止当前操作，请等待结算后发送补充要求", 409
            )
        if continuing:
            if previous.status not in {"succeeded", "failed", "cancelled"}:
                raise WorkflowError("assistant_task_settling", "当前回复尚未结算，请稍后继续", 409)
            if inputs.model_config_id is None and not model_unchanged(self.session, previous):
                raise WorkflowError(
                    "assistant_model_changed",
                    "当前任务的模型配置已被修改，请新建任务后继续。已有成果仍然保留。",
                    409,
                )
            if dao.has_active_operations(task.id):
                raise Conflict("当前操作尚未结算，请先核对原任务状态")
            if inputs.model_config_id is not None:
                model_id, snapshot = self.select_task_model(inputs.model_config_id)
        message = self._input_locked(
            conversation,
            task,
            inputs,
            key,
            request_hash,
            snapshot,
            director_targets,
        )
        if continuing:
            close_unstarted_calls(self.session, previous)
            run = new_attempt_locked(
                self.session,
                conversation,
                task,
                message,
                model_id if model_id is not None else previous.model_config_id,
                snapshot,
                previous,
                settings=self.settings,
                tool_lookup=self.tool_lookup,
            )
            task_event(self.session, conversation, task, "task.resumed", run=run)
        else:
            run = previous or new_attempt_locked(
                self.session,
                conversation,
                task,
                message,
                model_id,
                snapshot,
                settings=self.settings,
                tool_lookup=self.tool_lookup,
            )
        self.session.flush()
        return self._accepted(conversation, task, run, message)

    def _inherit_conversation_skills_locked(self, conversation, execution_target):
        from short_drama.agent.skill.progressive import freeze_catalog_locked, skill_index

        prior = self.session.scalar(
            select(AgentTask)
            .where(AgentTask.conversation_id == conversation.id)
            .order_by(AgentTask.id.desc())
            .limit(1)
        )
        if prior is None:
            return []
        ordered_ids: list[str] = [
            str(item["id"]) for item in (prior.selected_skills or []) if item.get("id")
        ]
        operations = self.session.scalars(
            select(AgentOperation)
            .where(
                AgentOperation.task_id == prior.id,
                AgentOperation.tool_name.in_(("runtime__load_skill", "runtime__release_skill")),
                AgentOperation.status == "succeeded",
            )
            .order_by(AgentOperation.id)
        ).all()
        active_by_activation: dict[str, str] = {}
        released_ids: set[str] = set()
        for op in operations:
            result = op.result or {}
            if op.tool_name == "runtime__load_skill":
                record = result.get("activation_record") or {}
                activation_id = str(record.get("id") or result.get("activation_id") or "")
                skill_id = str(
                    (record.get("skill") or {}).get("id") or result.get("skill_id") or ""
                )
                if activation_id and skill_id:
                    active_by_activation[activation_id] = skill_id
                    released_ids.discard(skill_id)
            else:
                activation_id = str(result.get("activation_id") or "")
                removed = active_by_activation.pop(activation_id, None)
                if removed and removed not in active_by_activation.values():
                    released_ids.add(removed)
        for skill_id in active_by_activation.values():
            if skill_id not in ordered_ids:
                ordered_ids.append(skill_id)
        candidate_ids = [
            skill_id for skill_id in dict.fromkeys(ordered_ids) if skill_id not in released_ids
        ]
        if not candidate_ids:
            return []
        catalog = {
            item["id"]: item
            for item in freeze_catalog_locked(
                self.session,
                conversation.owner_user_id,
                self.settings,
                tool_lookup=self.tool_lookup,
            )
        }
        mode = execution_target.mode if execution_target is not None else None
        inherited = []
        for skill_id in candidate_ids:
            item = catalog.get(skill_id)
            if item is None or item.get("issues"):
                continue
            if mode is not None and mode not in item.get("modes", []):
                continue
            inherited.append(skill_index(item))
        return inherited

    def _accepted(self, conversation, task, run, message):
        event_metadata = self._message_event_metadata([message]).get(str(message.id))
        return TaskMessageAccepted(
            message=self._message_read(message, event_metadata),
            task=read_task(self.session, task),
            run=read_run(self.session, run),
            cursor=conversation.next_event_seq - 1,
        )
