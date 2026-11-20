"""Discover owned live task sources using their frozen execution targets."""

from sqlalchemy import func, select

from short_drama.dao.assistant.tasks.task import ACTIVE_TASKS
from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.tasks.task import AgentTask


class WorkbenchSourceDAO:
    def __init__(self, session):
        self.session = session

    def page(self, owner, project_id, workspace_id, offset, limit):
        conditions = (
            AgentConversation.owner_user_id == owner,
            AgentConversation.status == "active",
            AgentConversation.scope_version == 3,
            AgentTask.status.in_(ACTIVE_TASKS),
            AgentTask.execution_target["mode"].as_string() == "standard",
            AgentTask.execution_target["project_id"].as_string() == str(project_id),
            AgentTask.execution_target["workspace_id"].as_string() == str(workspace_id),
        )
        sources = (
            select(AgentConversation.id)
            .join(AgentTask, AgentTask.conversation_id == AgentConversation.id)
            .where(*conditions)
            .distinct()
        )
        total = self.session.scalar(select(func.count()).select_from(sources.subquery()))
        ids = list(
            self.session.scalars(sources.order_by(AgentConversation.id).offset(offset).limit(limit))
        )
        rows = self.session.execute(
            select(AgentConversation.id, AgentConversation.next_event_seq, AgentTask.id)
            .join(AgentTask, AgentTask.conversation_id == AgentConversation.id)
            .where(*conditions, AgentConversation.id.in_(ids))
            .order_by(AgentConversation.id, AgentTask.id)
        )
        items = {}
        for conversation_id, next_seq, task_id in rows:
            item = items.setdefault(
                conversation_id,
                {
                    "conversation_id": str(conversation_id),
                    "task_ids": [],
                    "cursor": next_seq - 1,
                },
            )
            item["task_ids"].append(str(task_id))
        return {"items": list(items.values()), "total": total, "offset": offset, "limit": limit}
