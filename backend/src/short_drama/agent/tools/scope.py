"""Trusted execution identity and applied input boundaries for all project tools."""

from sqlalchemy import select

from short_drama.agent.memory.sources import restricted_messages
from short_drama.core.exceptions import WorkflowError
from short_drama.domain.assistant.conversations.models import AgentConversation, AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall
from short_drama.domain.assistant.execution.scope import AgentExecutionScope
from short_drama.domain.assistant.tasks.task import AgentTaskInput


def task_tool_scope(session, conversation, task, operation):
    run = session.get(AgentRun, operation.run_id)
    scope = session.get(AgentExecutionScope, operation.scope_id)
    call = session.get(AgentToolCall, operation.tool_call_id)
    owner = session.scalar(
        select(AgentConversation.owner_user_id).where(
            AgentConversation.id == task.conversation_id,
            AgentConversation.status == "active",
        )
    )
    if (
        run is None
        or run.task_id != task.id
        or operation.task_id != task.id
        or run.initiated_by != owner
        or owner != conversation.owner_user_id
        or scope is None
        or scope.run_id != run.id
        or scope.owner_user_id != owner
        or call is None
        or call.run_id != run.id
        or call.scope_id != scope.id
        or call.tool_name != operation.tool_name
    ):
        raise WorkflowError("assistant_tool_scope", "工具不属于当前可信任务", 403)
    if task.effective_state.get("creative_turn") or task.effective_state.get("director"):
        from short_drama.agent.task.director import task_allows_tool

        if not task_allows_tool(task, operation.tool_name):
            raise WorkflowError("director_review_required", "导演任务只能提出拍摄计划", 403)
    session.info["assistant_scope"] = (run.id, scope.id)
    source = session.execute(
        select(AgentMessage, AgentTaskInput)
        .join(
            AgentTaskInput,
            AgentTaskInput.message_id == AgentMessage.id,
        )
        .where(
            AgentTaskInput.task_id == task.id,
            AgentTaskInput.input_revision <= operation.input_revision,
            AgentTaskInput.applied_plan_revision.is_not(None),
            AgentMessage.role == "user",
            AgentMessage.conversation_id == conversation.id,
        )
        .order_by(AgentTaskInput.input_revision.desc())
        .limit(1)
    ).one_or_none()
    restricted, _ = restricted_messages(session, conversation.id)
    if source is None or source[0].id in restricted:
        raise WorkflowError("assistant_input_scope", "当前任务没有可用的已应用用户输入", 403)
    return {"message": source[0], "input": source[1], "snapshot": task.context_snapshot}
