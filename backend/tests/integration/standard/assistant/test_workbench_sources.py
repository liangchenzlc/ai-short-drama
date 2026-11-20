"""Workbench source discovery uses owned live tasks and frozen native scope."""

import pytest

from short_drama.agent.task.events import task_event
from short_drama.core.exceptions import NotFound
from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.tasks.task import AgentTask
from short_drama.domain.identity.accounts.user import User
from short_drama.service.base import utcnow
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assistant.test_agent_subtasks import new_project_task
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace,
    task_service,
)

pytestmark = pytest.mark.integration
task_workspace = harness_workspace


def test_sources_filter_owner_frozen_workspace_and_terminal_tasks_with_real_cursor(task_workspace):
    first, pid = new_project_task(task_workspace)
    second, _ = new_project_task(task_workspace, project_id=pid)
    other, _ = new_project_task(task_workspace)
    factory, settings, _ = task_workspace
    wid = first.task.execution_target.workspace_id
    with factory() as session:
        service = task_service(session, settings)
        page = service.workbench_sources(pid, wid, 0, 1)
        next_page = service.workbench_sources(pid, wid, 1, 1)
        assert page.total == next_page.total == 2
        assert {item.conversation_id for item in [*page.items, *next_page.items]} == {
            first.task.conversation_id,
            second.task.conversation_id,
        }
        assert page.items[0].task_ids == [first.task.id]
        assert page.items[0].cursor == first.cursor
        session.rollback()
        conversation = session.get(AgentConversation, first.task.conversation_id)
        task = session.get(AgentTask, first.task.id)
        event = task_event(session, conversation, task, "task.state", status="running")
        session.commit()
        refreshed = service.workbench_sources(pid, wid)
        assert refreshed.items[0].cursor == event.seq
        session.rollback()
        session.get(AgentTask, first.task.id).status = "succeeded"
        session.commit()
        assert [item.conversation_id for item in service.workbench_sources(pid, wid).items] == [
            second.task.conversation_id
        ]
        session.rollback()
        other_target = other.task.execution_target
        assert [
            item.conversation_id
            for item in service.workbench_sources(
                other_target.project_id, other_target.workspace_id
            ).items
        ] == [other.task.conversation_id]
        with pytest.raises(NotFound):
            service.workbench_sources(pid, other_target.workspace_id)


def test_source_owner_and_archived_conversation_do_not_leak(task_workspace):
    accepted, pid = new_project_task(task_workspace)
    archived, _ = new_project_task(task_workspace, project_id=pid)
    factory, settings, _ = task_workspace
    wid = accepted.task.execution_target.workspace_id
    with factory() as session:
        service = task_service(session, settings)
        session.add(
            User(
                id=2,
                username="source-other",
                display_name="Other",
                email="source-other@example.test",
                password_hash="fixture",
                status="active",
                email_verified_at=utcnow(),
                created_at=utcnow(),
            )
        )
        session.flush()
        session.get(AgentConversation, archived.task.conversation_id).status = "deleted"
        session.commit()
        owned = service.workbench_sources(pid, wid)
        assert [item.conversation_id for item in owned.items] == [accepted.task.conversation_id]
        second = task_service(session, settings, owner=2)
        foreign = second.create_global_conversation({}, "foreign-source")
        session.add(
            AgentTask(
                id=next_id(),
                conversation_id=foreign.id,
                goal="foreign",
                execution_target={
                    "mode": "standard",
                    "project_id": str(pid),
                    "workspace_id": str(wid),
                },
            )
        )
        session.commit()
        with pytest.raises(NotFound):
            second.workbench_sources(pid, wid)
        page = task_service(session, settings).workbench_sources(pid, wid)
        assert [item.conversation_id for item in page.items] == [accepted.task.conversation_id]
