"""Paid assistant submissions require a live, frozen media request."""

import pytest

from short_drama.domain import AIGenerationRecord, AsyncTask
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.operations.media import AgentMediaRequest
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.service.generations.runtime.access import lock_resource_project, may_submit
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_workbench
from tests.unit.standard.assistant.test_creation_history_scope import assistant_history


@pytest.mark.parametrize(
    "linked,enabled,cancelled,allowed",
    [
        (False, True, False, False),
        (True, True, False, True),
        (True, False, False, False),
        (True, True, True, False),
    ],
)
def test_assistant_generation_requires_live_media_authority(linked, enabled, cancelled, allowed):
    with generation_session() as session:
        project = new_workbench(session)
        history = assistant_history(
            session,
            project,
            workspace_id=project.active_workspace_id,
            tool_name="workbench__submit_generation_batch",
        )
        with session.begin():
            run = session.get(AgentRun, history.run.id)
            run.status, run.finished_at, run.cancel_requested = "running", None, int(cancelled)
            task = AsyncTask(
                id=21,
                project_id=project.id,
                initiated_by=1,
                service_type="image",
                status="queued",
                idempotency_key="media-access",
                request_hash="d" * 64,
            )
            session.add(task)
            session.flush()
            session.add(
                AIGenerationRecord(
                    id=22,
                    task_id=21,
                    call_no=1,
                    config_id=run.model_config_id,
                    config_snapshot={"agent_managed": True},
                    request_data={},
                )
            )
            if linked:
                operation = session.get(AgentOperation, history.operation.id)
                operation.status, operation.phase, operation.finished_at = (
                    "waiting_media",
                    "waiting_media",
                    None,
                )
                session.add(
                    AgentMediaRequest(
                        id=23,
                        task_id=history.task.id,
                        operation_id=operation.id,
                        item_index=1,
                        media_kind="image",
                        requested_count=1,
                        generation_task_id=21,
                        frozen_target={"kind": "asset", "project_id": str(project.id)},
                        frozen_request={},
                        reservation_state="reserved",
                        status="accepted",
                    )
                )
        with session.begin():
            lock_resource_project(session, AsyncTask, task.id, project_id=project.id)
            assert may_submit(session, task, agent_enabled=enabled) is allowed
