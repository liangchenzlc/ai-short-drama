"""Blocked conversations cannot consume the publisher's candidate window."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from short_drama.agent.core.access import lock_run
from short_drama.agent.runtime.publishing import RuntimePublishing
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.service.base import utcnow
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    new_task,
    task_service,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_workspace as task_workspace,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "blocker_status", ["queued", "running", "waiting_generation", "waiting_input"]
)
def test_fifty_blocked_runs_do_not_starve_an_independent_conversation(
    task_workspace, blocker_status
):
    factory, settings, model = task_workspace
    _, accepted = new_task(task_workspace)
    with factory() as session:
        blocker = session.get(AgentRun, accepted.run.id)
        blocker.status, blocker.message_status = blocker_status, "idle"
        snapshot = {
            column.name: getattr(blocker, column.name)
            for column in AgentRun.__table__.columns
            if not column.primary_key and column.computed is None
        }
        blocked_ids = [next_id() for _ in range(50)]
        session.execute(
            AgentRun.__table__.insert(),
            [
                {
                    **snapshot,
                    "id": identifier,
                    "trigger_revision": number + 1,
                    "status": "queued",
                    "message_status": "pending",
                }
                for number, identifier in enumerate(blocked_ids)
            ],
        )
        session.commit()
        service = task_service(session, settings)
        independent = service.create_global_conversation({}, uuid4().hex)
        ready = service.send_task_message(
            independent.id,
            {"content": "independent", "model_config_id": model},
            uuid4().hex,
        )

    publisher = RuntimePublishing(factory, settings)
    publication = publisher.claim_publish()
    assert publication is not None and publication["run_id"] == ready.run.id
    assert publisher.claim_publish() is None
    with factory() as session:
        assert session.get(AgentRun, ready.run.id).message_status == "publishing"
        assert set(
            session.scalars(select(AgentRun.message_status).where(AgentRun.id.in_(blocked_ids)))
        ) == {"pending"}


def test_publish_keeps_earlier_queued_runs_first_and_fences_settlement(task_workspace):
    factory, settings, model = task_workspace
    conversation, first = new_task(task_workspace)
    with factory() as session:
        later = task_service(session, settings).send_task_message(
            conversation.id,
            {"new_task": True, "content": "later", "model_config_id": model},
            uuid4().hex,
        )
    now = utcnow()
    with factory.begin() as session:
        session.get(AgentRun, first.run.id).next_run_at = now + timedelta(hours=1)
        session.get(AgentRun, later.run.id).next_run_at = now - timedelta(minutes=2)
    publisher = RuntimePublishing(factory, settings)
    assert publisher.claim_publish() is None
    with factory.begin() as session:
        session.get(AgentRun, first.run.id).next_run_at = now - timedelta(minutes=1)
    publication = publisher.claim_publish()
    assert publication is not None and publication["run_id"] == first.run.id
    assert not publisher.publish_result(**{**publication, "token": "stale"}, success=True)
    assert not publisher.publish_result(
        **{**publication, "version": publication["version"] + 1}, success=True
    )
    assert publisher.publish_result(**publication, success=True)
    assert publisher.claim_publish() is None
    with factory.begin() as session:
        run = session.get(AgentRun, first.run.id)
        run.status, run.finished_at = "succeeded", utcnow()
    publication = publisher.claim_publish()
    assert publication is not None and publication["run_id"] == later.run.id


@pytest.mark.parametrize("status", ["queued", "running"])
def test_publish_skips_locked_conversations_and_can_publish_a_running_run(task_workspace, status):
    factory, settings, model = task_workspace
    _, first = new_task(task_workspace)
    with factory() as session:
        service = task_service(session, settings)
        other = service.create_global_conversation({}, uuid4().hex)
        second = service.send_task_message(
            other.id, {"content": "independent", "model_config_id": model}, uuid4().hex
        )
    with factory.begin() as session:
        run = session.get(AgentRun, first.run.id)
        run.status = status
        second_run = session.get(AgentRun, second.run.id)
        # Completed history can make ORDER BY id LIMIT 1 choose a global ID scan.
        snapshot = {
            column.name: getattr(second_run, column.name)
            for column in AgentRun.__table__.columns
            if not column.primary_key and column.computed is None
        }
        session.execute(
            AgentRun.__table__.insert(),
            [
                {
                    **snapshot,
                    "id": next_id(),
                    "trigger_revision": number + 1,
                    "status": "succeeded",
                    "message_status": "idle",
                    "finished_at": utcnow(),
                }
                for number in range(50)
            ],
        )
        session.flush()
        session.execute(text("ANALYZE TABLE agent_runs"))
    publisher = RuntimePublishing(factory, settings)
    with factory.begin() as locked:
        assert lock_run(locked, first.run.id) is not None
        publication = publisher.claim_publish()
        assert publication is not None and publication["run_id"] == second.run.id
    publication = publisher.claim_publish()
    assert publication is not None and publication["run_id"] == first.run.id
