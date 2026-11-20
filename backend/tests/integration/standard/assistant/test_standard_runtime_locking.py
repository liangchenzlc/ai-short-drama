"""Global native tools keep one Project-first lock order through the real graph."""

from threading import Event

import pytest
from sqlalchemy import event, select

from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.projects.management.project import ProjectService
from tests.integration.standard.assistant.test_agent_runtime import runtime_for
from tests.integration.standard.assistant.test_agent_subtasks import new_project_task
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace,
    task_actor,
)
from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_subject

pytestmark = pytest.mark.integration
task_workspace = harness_workspace


def test_global_standard_parallel_reads_and_plan_lock_project_before_private_rows(task_workspace):
    factory, settings, _ = task_workspace
    accepted, project_id = new_project_task(task_workspace)
    target = accepted.task.execution_target.model_dump(mode="json", exclude_none=True)
    with factory() as session:
        session.info["actor"] = task_actor()
        project = ProjectService(session).get(project_id)
        subject = new_subject(session, project, kind="character", name="parallel character")
        asset = new_asset(session, project, kind="character", name="parallel asset")
        episode = new_episode(session, project, title="parallel episode")
        shot = new_shot(session, project, episode, script="parallel shot")
        UserCreationDraftService(session).save_for_scope(
            project.id,
            project.active_workspace_id,
            "asset_image",
            asset.id,
            {"input_text": "parallel prompt"},
        )
    describe = "runtime__describe_creation_target"
    read = "workbench__read_standard_workspace"
    plan = "runtime__update_plan"
    steps = [{"title": "Read native workbench", "status": "in_progress"}]
    tracking = Event()
    transactions = []
    results = {}

    def begin(connection):
        locks = []
        connection.info["standard_runtime_locks"] = locks
        transactions.append(locks)

    def record(connection, _cursor, statement, _parameters, _context, _many):
        if tracking.is_set() and "FOR UPDATE" in statement:
            table = statement.split("\nFROM ", 1)[-1].split()[0]
            connection.info["standard_runtime_locks"].append(table)

    def parallel(_body):
        tracking.set()
        scope = {"project_id": project_id, "workspace_id": target["workspace_id"]}
        return calls(
            ("describe", describe, {}),
            (
                "subject",
                read,
                {**scope, "query": {"kind": "subject", "subject_id": str(subject.id)}},
            ),
            (
                "settings",
                read,
                {
                    **scope,
                    "query": {
                        "kind": "generation_settings",
                        "purpose": "asset_image",
                        "object_id": str(asset.id),
                    },
                },
            ),
            ("shots", read, {**scope, "query": {"kind": "shots", "episode_id": str(episode.id)}}),
            ("plan", plan, {"steps": steps}),
        )

    def completed(body):
        results.update(
            {
                name: tool_result(body, name)
                for name in ("describe", "subject", "settings", "shots", "plan")
            }
        )
        return {"text": "Parallel native reads and plan completed"}

    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [describe, read, plan]})),
            parallel,
            completed,
        ],
        title_reply={"text": "Parallel native tools"},
    )
    engine = factory.kw["bind"]
    event.listen(engine, "begin", begin)
    event.listen(engine, "before_cursor_execute", record)
    try:
        runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    finally:
        event.remove(engine, "before_cursor_execute", record)
        event.remove(engine, "begin", begin)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        assert session.get(AgentConversation, run.conversation_id).project_id is None
        assert session.get(AgentTask, run.task_id).plan == {"steps": steps}
        operations = session.scalars(
            select(AgentOperation).where(AgentOperation.run_id == run.id)
        ).all()
        assert len(operations) == 6
        assert all(item.status == "succeeded" for item in operations)
    assert results["describe"]["target"] == target
    assert results["subject"]["subject"]["name"] == subject.name
    assert results["settings"]["generation_settings"]["input_text"] == "parallel prompt"
    assert results["shots"]["items"][0]["id"] == str(shot.id)
    assert results["plan"]["updated"] is True
    private_transactions = [locks for locks in transactions if "agent_conversations" in locks]
    assert len(private_transactions) >= 5
    assert all(locks[0] == "projects" for locks in private_transactions), private_transactions
