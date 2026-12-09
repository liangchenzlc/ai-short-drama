"""History message projections and subject scope references."""

from sqlalchemy import select

from short_drama.agent.context.attachments import historical_attachment_keys
from short_drama.agent.context.subjects import subject_memory_keys
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask, AgentTaskInput


def selected_keys(task):
    return subject_memory_keys(task.context_snapshot)


def reply_source_references(task, message_data):
    keys = message_data.get("additional_kwargs", {}).get("subject_keys", [])
    if not keys:
        return []
    return [
        {
            "type": "subject_scope",
            "keys": sorted(
                set(keys)
                | selected_keys(task)
                | set(task.effective_state.get("legacy_subject_keys", []))
            ),
        }
    ]


def message_subject_keys(message, tasks, legacy_attachments=None):
    scopes = [ref for ref in message.references if ref.get("type") == "subject_scope"]
    if scopes:
        keys = {key for ref in scopes for key in ref.get("keys", [])}
        if not any(ref.get("includes_attachments") for ref in scopes):
            keys.update((legacy_attachments or {}).get(message.task_id, set()))
        return sorted(keys)
    if message.task_id not in tasks:
        return []
    task = tasks[message.task_id]
    return sorted(
        selected_keys(task)
        | set(task.effective_state.get("legacy_subject_keys", []))
        | (legacy_attachments or {}).get(message.task_id, set())
    )


def message_sources(session, conversation_id, from_seq, to_seq, *, limit=200, message_ids=None):
    messages = session.scalars(
        select(AgentMessage)
        .where(
            AgentMessage.conversation_id == conversation_id,
            AgentMessage.seq >= from_seq,
            AgentMessage.seq <= to_seq,
            AgentMessage.id.in_(message_ids) if message_ids is not None else True,
        )
        .order_by(AgentMessage.seq)
        .limit(limit)
    ).all()
    if not messages:
        return []
    task_ids = {row.task_id for row in messages if row.task_id}
    tasks = (
        {
            row.id: row
            for row in session.scalars(select(AgentTask).where(AgentTask.id.in_(task_ids))).all()
        }
        if task_ids
        else {}
    )
    operations = (
        session.execute(
            select(
                AgentOperation.id,
                AgentOperation.task_id,
                AgentOperation.finished_at,
            ).where(AgentOperation.task_id.in_(task_ids), AgentOperation.status == "succeeded")
        ).all()
        if task_ids
        else []
    )
    inputs = dict(
        session.execute(
            select(AgentTaskInput.message_id, AgentTaskInput.applied_plan_revision).where(
                AgentTaskInput.message_id.in_([row.id for row in messages])
            )
        ).all()
    )
    legacy_attachments = historical_attachment_keys(session, task_ids)
    return [
        {
            "id": str(row.id),
            "seq": row.seq,
            "role": row.role,
            "row_version": str(row.row_version),
            "interrupted": any(ref.get("type") == "interrupted_response" for ref in row.references),
            "content": "这条助手回复在生成过程中中断，未构成完整回答。"
            if any(ref.get("type") == "interrupted_response" for ref in row.references)
            else row.content,
            "task_id": str(row.task_id) if row.task_id else None,
            "task_status": tasks[row.task_id].status if row.task_id in tasks else None,
            "input_applied": row.id not in inputs or inputs[row.id] is not None,
            "subject_keys": message_subject_keys(row, tasks, legacy_attachments)
            if row.role == "assistant" and row.task_id in tasks
            else [],
            "completed_operation_ids": [
                str(op.id)
                for op in operations
                if op.task_id == row.task_id
                and op.finished_at is not None
                and op.finished_at <= row.created_at
            ],
        }
        for row in messages
    ]
