"""Read settled model/tool groups without HTTP snapshots or raw provider bodies."""

from sqlalchemy import String, cast, select

from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.domain.assistant.tasks.task import AgentOperation


class AgentTranscriptDAO:
    def __init__(self, session):
        self.session = session

    def scope_skill_group(self, task_id, run_id, scope_id, operation_id):
        turn_id = self.session.scalar(
            select(AgentToolCall.turn_id)
            .join(
                AgentOperation,
                AgentOperation.tool_call_id == AgentToolCall.id,
            )
            .where(
                AgentOperation.id == operation_id,
                AgentOperation.task_id == task_id,
                AgentOperation.run_id == run_id,
                AgentOperation.scope_id == scope_id,
                AgentOperation.status == "succeeded",
                AgentOperation.tool_name == "runtime__load_skill",
            )
        )
        if turn_id is None:
            return []
        rows = self.session.execute(
            select(AgentToolCall, AgentOperation)
            .outerjoin(
                AgentOperation,
                AgentOperation.tool_call_id == AgentToolCall.id,
            )
            .where(
                AgentToolCall.turn_id == turn_id,
                AgentToolCall.run_id == run_id,
                AgentToolCall.scope_id == scope_id,
            )
            .order_by(AgentToolCall.call_index)
        ).all()
        if any(
            (call.status != "rejected" or not (call.result or {}).get("message"))
            if operation is None
            else operation.task_id != task_id
            or operation.status not in {"succeeded", "failed", "conflict"}
            for call, operation in rows
        ):
            return []
        return rows

    def scope_answer_messages(self, task_id, run_id, scope_id, restricted):
        identifiers = self.session.scalars(
            select(AgentMessage.id)
            .join(
                AgentOperation,
                AgentOperation.wait_state["answer_message_id"].as_string()
                == cast(AgentMessage.id, String),
            )
            .where(
                AgentOperation.task_id == task_id,
                AgentOperation.run_id == run_id,
                AgentOperation.scope_id == scope_id,
                AgentOperation.tool_name == "runtime__ask_user",
                AgentOperation.status == "succeeded",
                AgentOperation.wait_state["kind"].as_string() == "user_input",
                AgentOperation.wait_state["consumed"].as_boolean().is_(True),
                AgentMessage.task_id == task_id,
                AgentMessage.role == "user",
                AgentMessage.kind == "tool_answer",
                AgentMessage.id.not_in(restricted),
            )
            .order_by(AgentMessage.seq.desc())
            .limit(32)
        ).all()
        if not identifiers:
            return []
        return self.session.execute(
            select(AgentMessage.id, AgentMessage.seq, AgentMessage.content).where(
                AgentMessage.id.in_(identifiers)
            )
        ).all()

    def evidence(self, task_id, identifiers):
        return self.session.execute(
            select(
                AgentOperation.id,
                AgentOperation.status,
                AgentOperation.tool_name,
                AgentOperation.result_refs,
                AgentOperation.result,
                AgentOperation.changes,
                AgentToolCall.turn_id,
                AgentOperation.run_id,
                AgentOperation.scope_id,
                AgentToolCall.result.label("tool_result"),
            )
            .join(AgentToolCall, AgentToolCall.id == AgentOperation.tool_call_id)
            .where(AgentOperation.task_id == task_id, AgentOperation.id.in_(identifiers))
        ).all()
