"""Workspace regressions on disposable MySQL; the model protocol is a local double."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from short_drama.agent.runtime.executor import AgentRuntime
from short_drama.agent.task.state import apply_inputs_locked
from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask, AgentTaskInput
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace,
    new_task,
    task_actor,
    task_service,
)
from tests.support.assistant_runtime import RuntimeTransport

pytestmark = pytest.mark.integration
task_workspace = harness_workspace


def apply_inputs(workspace, accepted):
    factory, _settings, _model = workspace
    with factory.begin() as session:
        session.info["actor"] = task_actor()
        task = session.get(AgentTask, accepted.task.id)
        apply_inputs_locked(
            session,
            session.get(AgentConversation, task.conversation_id),
            task,
            session.get(AgentRun, accepted.run.id),
        )


def test_stopped_harness_message_creates_one_fresh_attempt_and_replays(task_workspace):
    conversation, accepted = new_task(task_workspace)
    factory, settings, _model = task_workspace
    with factory() as session:
        service = task_service(session, settings)
        stopped = service.control_task(accepted.task.id, {"kind": "stop"}, uuid4().hex)
        assert stopped.task.status == "stopped"
        body = {"task_id": accepted.task.id, "content": "继续完善人物动机"}
        resumed = service.send_task_message(conversation.id, body, "continue-original")
        replay = service.send_task_message(conversation.id, body, "continue-original")
        assert resumed.task.id == accepted.task.id
        assert resumed.task.status == "queued" and resumed.run.id != accepted.run.id
        assert replay.run.id == resumed.run.id and replay.message.id == resumed.message.id
        assert (
            len(session.scalars(select(AgentRun).where(AgentRun.task_id == accepted.task.id)).all())
            == 2
        )


@pytest.mark.parametrize("correction", ["改为雨夜悬疑", "分镜改为一百个", "改为5个"])
def test_user_corrections_keep_the_original_text_and_are_consumed_in_order(
    task_workspace, correction
):
    factory, settings, model = task_workspace
    with factory() as session:
        service = task_service(session, settings)
        conversation = service.create_global_conversation({}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id, {"content": "创建10个分镜", "model_config_id": model}, uuid4().hex
        )
        updated = service.send_task_message(
            conversation.id, {"task_id": accepted.task.id, "content": correction}, uuid4().hex
        )
    transport = RuntimeTransport(
        [{"text": "按用户最新更正继续"}], title_reply={"text": "Controlled conversation"}
    )
    AgentRuntime(factory, settings, transport=transport).execute(accepted.run.id, 1)
    contents = [message["content"] for message in transport.main_requests[0]["messages"]]
    assert contents.count(accepted.message.content) == contents.count(correction) == 1
    assert contents.index(accepted.message.content) < contents.index(correction)
    with factory() as session:
        inputs = session.scalars(
            select(AgentTaskInput)
            .where(AgentTaskInput.task_id == accepted.task.id)
            .order_by(AgentTaskInput.input_revision)
        ).all()
        assert [(item.input_revision, item.message_id) for item in inputs] == [
            (1, accepted.message.id),
            (2, updated.message.id),
        ]
        task = session.get(AgentTask, accepted.task.id)
        assert task.applied_input_revision == task.input_revision == 2
        assert "task_contract" not in task.effective_state


def test_stop_waits_for_every_inflight_operation(task_workspace):
    from short_drama.agent.task.controls import apply_controls_locked
    from short_drama.core.time import utcnow
    from short_drama.domain.assistant.execution.models import AgentToolCall
    from short_drama.service.assistant.execution.scope import AgentExecutionScopeService
    from short_drama.utils.snowflake import next_id
    from tests.integration.standard.assistant.test_execution_scopes import calls_for
    from tests.integration.standard.assistant.test_graph_checkpointer import bound

    conversation, accepted = new_task(task_workspace)
    graph = bound(task_workspace, accepted)
    root = AgentExecutionScopeService(graph).root()
    calls = calls_for(graph.factory, accepted, root.id)
    with graph.factory.begin() as session:
        session.get(AgentRun, accepted.run.id).status = "running"
        for call_id in calls:
            session.add(
                AgentOperation(
                    id=next_id(),
                    task_id=accepted.task.id,
                    run_id=accepted.run.id,
                    scope_id=root.id,
                    tool_call_id=call_id,
                    tool_name="task",
                    plan_revision=1,
                    input_revision=1,
                    payload_hash="a" * 64,
                    arguments={},
                    result_refs=[],
                    changes=[],
                )
            )
    _, settings, _ = task_workspace
    with graph.factory() as session:
        response = task_service(session, settings).control_task(
            accepted.task.id, {"kind": "stop"}, uuid4().hex
        )
        assert response.task.control_state == "stop_pending"
        assert response.run.status == "running"
    with graph.factory() as session:
        assert session.get(AgentRun, accepted.run.id).cancel_requested == 1
    for index, call_id in enumerate(calls):
        with graph.factory.begin() as session:
            task = session.get(AgentTask, accepted.task.id)
            run = session.get(AgentRun, accepted.run.id)
            conv = session.get(AgentConversation, conversation.id)
            op = session.scalar(
                select(AgentOperation).where(AgentOperation.tool_call_id == call_id)
            )
            op.status, op.phase, op.finished_at = "succeeded", "terminal", utcnow()
            session.get(AgentToolCall, call_id).status = "succeeded"
            session.flush()
            applied = apply_controls_locked(session, conv, task, run)
            assert applied is (index == 2)
            assert task.control_state == ("none" if index == 2 else "stop_pending")
    with graph.factory() as session:
        assert session.get(AgentTask, accepted.task.id).status == "stopped"


def test_native_target_freezes_second_workspace_episode_and_rejects_foreign_ids(task_workspace):
    from short_drama.core.exceptions import NotFound, WorkflowError
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from tests.support.workbench_fixtures import new_episode, new_workbench

    factory, settings, model = task_workspace
    with factory() as session:
        service = task_service(session, settings)
        project = new_workbench(session)
        switched, _ = WorkspaceService(session).create_workspace(
            project.id,
            {
                "project_row_version": project.row_version,
                "active_workspace_id": project.active_workspace_id,
                "settings_row_version": 1,
                "archive_current": True,
            },
            idempotency_key=uuid4().hex,
        )
        project = switched.project
        first, second = new_episode(session, project), new_episode(session, project)
        other = new_workbench(session)
        foreign_episode = new_episode(session, other)
        conversation = service.create_global_conversation({"project_id": project.id}, uuid4().hex)
        target = {
            "mode": "standard",
            "project_id": str(project.id),
            "workspace_id": str(project.active_workspace_id),
            "episode_id": str(second.id),
        }
        accepted = service.send_task_message(
            conversation.id,
            {
                "content": "完善第2集",
                "model_config_id": model,
                "execution_target": target,
            },
            uuid4().hex,
        )
        assert accepted.task.execution_target.model_dump(mode="json", exclude_none=True) == target
        updated = service.send_task_message(
            conversation.id,
            {
                "task_id": accepted.task.id,
                "content": "继续原集",
            },
            uuid4().hex,
        )
        assert updated.task.execution_target.episode_id == second.id
        with pytest.raises(WorkflowError) as moved:
            service.send_task_message(
                conversation.id,
                {
                    "task_id": accepted.task.id,
                    "content": "换一集",
                    "execution_target": {**target, "episode_id": str(first.id)},
                },
                uuid4().hex,
            )
        assert moved.value.code == "scope_mismatch"
        for changed in (
            {"workspace_id": str(other.active_workspace_id)},
            {"episode_id": str(foreign_episode.id)},
        ):
            with pytest.raises(NotFound):
                service.send_task_message(
                    conversation.id,
                    {
                        "new_task": True,
                        "content": "非法目标",
                        "model_config_id": model,
                        "execution_target": {**target, **changed},
                    },
                    uuid4().hex,
                )


def test_legacy_native_target_returns_explicit_error_without_rebinding(task_workspace):
    from short_drama.agent.task.state import read_task
    from short_drama.core.exceptions import WorkflowError

    _conversation, accepted = new_task(task_workspace)
    factory, _settings, _model = task_workspace
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        task.execution_target = {"mode": "standard", "project_id": "1"}
        with pytest.raises(WorkflowError) as caught:
            read_task(session, task, active_operation=None)
        assert caught.value.code == "assistant_target_incomplete"


def test_native_references_freeze_saved_fields_and_enforce_real_ownership(task_workspace):
    from short_drama.core.exceptions import NotFound
    from short_drama.dao.assistant.context.context import AssistantContextDAO
    from short_drama.schemas.assistant.operations.tool_inputs import ReadSelectedSubjects
    from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
    from short_drama.service.assistant.context.subject import freeze_subject, read_selected_snapshot
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from tests.support.workbench_fixtures import new_workbench, new_workbench_graph

    factory, settings, _model = task_workspace
    with factory() as session:
        task_service(session, settings)
        graph = new_workbench_graph(session)
        project, episode = graph.project, graph.episodes[1]
        saved = UserCreationDraftService(session).save_for_scope(
            project.id,
            project.active_workspace_id,
            "asset_image",
            graph.assets[0].id,
            {"input_text": "雨夜肖像"},
        )
        identities = [
            ("workspace", project.active_workspace_id, 2, None),
            ("story", project.active_workspace_id, 2, None),
            ("episode", episode.id, episode.row_version, None),
            ("subject", graph.subject.id, graph.subject.row_version, None),
            ("generation_settings", graph.assets[0].id, saved.row_version, "asset_image"),
        ]
        frozen = []
        for kind, identifier, revision, purpose in identities:
            reference = TaskSubjectReference(
                project_id=project.id,
                workspace_id=project.active_workspace_id,
                episode_id=episode.id if kind == "episode" else None,
                purpose=purpose,
                source_kind="project",
                source_id=str(project.id),
                kind=kind,
                id=str(identifier),
                revision=revision,
            )
            frozen.append(freeze_subject(AssistantContextDAO(session), 1, reference))
        assert frozen[2]["fields"]["script"] == "两人在旧站相见"
        assert frozen[4]["fields"]["input_text"] == "雨夜肖像"
        session.commit()
        EpisodeService(session).patch(
            project.id,
            project.active_workspace_id,
            episode.id,
            {"row_version": episode.row_version, "script": "改后的剧本"},
        )
        result = read_selected_snapshot(
            session, 1, {"subjects": frozen}, ReadSelectedSubjects(ids=[frozen[2]["subject_key"]])
        )
        assert "两人在旧站相见" in result["subjects"][0]["content"]
        assert result["subjects"][0]["source_changed"]
        session.commit()
        other = new_workbench(session)
        with pytest.raises(NotFound):
            freeze_subject(
                AssistantContextDAO(session),
                1,
                reference.model_copy(update={"workspace_id": other.active_workspace_id}),
            )
        with pytest.raises(NotFound):
            freeze_subject(AssistantContextDAO(session), 2, reference)


def test_created_episode_can_be_handed_off_and_carried_to_a_new_attempt(task_workspace):
    import json

    from short_drama.agent.context.business_scope import assistant_invocation_locked
    from short_drama.domain.assistant.execution.models import AgentToolCall
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.service.assistant.execution.scope import AgentExecutionScopeService
    from short_drama.service.base import utcnow
    from short_drama.utils.snowflake import next_id
    from tests.integration.standard.assistant.test_business_invocations import scope_operation
    from tests.integration.standard.assistant.test_graph_checkpointer import bound
    from tests.support.workbench_fixtures import new_episode, new_workbench

    factory, settings, model = task_workspace
    with factory() as session:
        service = task_service(session, settings)
        project = new_workbench(session)
        original = new_episode(session, project, title="原集")
        conversation = service.create_global_conversation({"project_id": project.id}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id,
            {
                "content": "创建新一集后继续",
                "model_config_id": model,
                "execution_target": {
                    "mode": "standard",
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                    "episode_id": str(original.id),
                },
                "subject_selection": {
                    "expected_input_revision": "0",
                    "subjects": [
                        {
                            "project_id": str(project.id),
                            "workspace_id": str(project.active_workspace_id),
                            "episode_id": str(original.id),
                            "source_kind": "project",
                            "source_id": str(project.id),
                            "kind": "episode",
                            "id": str(original.id),
                            "revision": str(original.row_version),
                        }
                    ],
                },
            },
            uuid4().hex,
        )
        created = new_episode(session, project, title="真正新建的集", script="新集正文")
    apply_inputs(task_workspace, accepted)
    graph = bound(task_workspace, accepted)
    scopes = AgentExecutionScopeService(graph)
    root = scopes.root()
    write_id = scope_operation(factory, accepted, root.id, "workbench__apply_standard_patch")
    after = {
        "row_version": str(created.row_version),
        "workspace_id": str(created.workspace_id),
        "title": created.title,
    }
    changes = [{"kind": "episode", "id": str(created.id), "before": None, "after": after}]
    result = {"project_id": str(project.id), "workspace_id": str(project.active_workspace_id)}
    with factory.begin() as session:
        receipt = BusinessToolInvocation(
            id=next_id(),
            owner_user_id=1,
            tool_name="workbench__apply_standard_patch",
            request_id=uuid4().hex,
            arguments_hash="a" * 64,
            source="assistant",
            status="succeeded",
            result_refs=[{"kind": "episode", "id": str(created.id)}],
            changes=changes,
            result=result,
            created_at=utcnow(),
            finished_at=utcnow(),
        )
        session.add(receipt)
        session.flush()
        operation = session.get(AgentOperation, write_id)
        operation.business_invocation_id = receipt.id
        operation.result, operation.changes, operation.result_refs = (
            result,
            changes,
            receipt.result_refs,
        )
        operation.status, operation.phase, operation.finished_at = "succeeded", "terminal", utcnow()
        session.get(AgentToolCall, operation.tool_call_id).status = "succeeded"
    with factory() as session:
        task_service(session, settings).send_task_message(
            conversation.id,
            {
                "task_id": accepted.task.id,
                "content": "移除原集引用，继续新建集",
                "subject_selection": {"expected_input_revision": "1", "subjects": []},
            },
            uuid4().hex,
        )
    apply_inputs(task_workspace, accepted)
    with factory.begin() as session:
        authority = assistant_invocation_locked(
            session,
            session.get(AgentConversation, conversation.id),
            session.get(AgentTask, accepted.task.id),
            session.get(AgentRun, accepted.run.id),
            session.get(AgentOperation, write_id),
        ).scope
        assert authority.allowed_subjects["episode"] == frozenset({str(created.id)})
        assert not authority.allowed_subjects["workspace"]
    handoff = (
        "读取新建集\n```workbench-inputs\n"
        + json.dumps({"subjects": [f"episode:{created.id}"]})
        + "\n```"
    )
    delegate_id = scope_operation(
        factory,
        accepted,
        root.id,
        "task",
        {"parsed": {"description": handoff, "subagent_type": "workbench-task"}},
        input_revision=2,
    )
    with factory() as session:
        operation = session.get(AgentOperation, delegate_id)
        provider = session.get(AgentToolCall, operation.tool_call_id).provider_call_id
    scopes.for_delegation(accepted.run.id, root.id, provider, fence=graph.fence, memory_epoch=0)
    with factory.begin() as session:
        operation = session.get(AgentOperation, delegate_id)
        inputs = operation.result["delegation_inputs"]
        episode = inputs["context_snapshot"]["subjects"][0]
        assert episode["id"] == episode["episode_id"] == str(created.id)
        assert inputs["execution_target"]["episode_id"] == str(original.id)
        operation.status, operation.phase, operation.finished_at = "succeeded", "terminal", utcnow()
        session.get(AgentToolCall, operation.tool_call_id).status = "succeeded"
    with factory() as session:
        service = task_service(session, settings)
        service.control_task(accepted.task.id, {"kind": "stop"}, uuid4().hex)
        resumed = service.send_task_message(
            conversation.id,
            {
                "task_id": accepted.task.id,
                "content": "继续新建集的正文",
            },
            uuid4().hex,
        )
        assert resumed.run.id != accepted.run.id
        pending = session.scalars(
            select(AgentTaskInput)
            .where(AgentTaskInput.task_id == accepted.task.id)
            .order_by(AgentTaskInput.input_revision.desc())
        ).first()
        carried = pending.payload["context_snapshot"]["subjects"][0]
        assert carried["id"] == carried["episode_id"] == str(created.id)
        assert pending.payload["execution_target"]["episode_id"] == str(original.id)


def test_only_successful_native_reads_in_the_current_scope_grant_subjects(task_workspace):
    from short_drama.agent.context.business_scope import assistant_invocation_locked
    from short_drama.dao.assistant.context.context import AssistantContextDAO
    from short_drama.domain.assistant.execution.models import AgentToolCall
    from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
    from short_drama.service.assistant.context.subject import freeze_subject
    from short_drama.service.assistant.execution.scope import AgentExecutionScopeService
    from short_drama.service.base import utcnow
    from tests.integration.standard.assistant.test_business_invocations import scope_operation
    from tests.integration.standard.assistant.test_graph_checkpointer import bound
    from tests.support.workbench_fixtures import new_subject, new_workbench

    factory, settings, model = task_workspace
    with factory() as session:
        service = task_service(session, settings)
        project = new_workbench(session)
        subjects = [
            new_subject(session, project, kind="character", name=f"人物{index}")
            for index in range(5)
        ]
        references = [
            TaskSubjectReference(
                project_id=project.id,
                workspace_id=project.active_workspace_id,
                source_kind="project",
                source_id=str(project.id),
                kind="subject",
                id=str(subject.id),
                revision=subject.row_version,
            )
            for subject in subjects
        ]
        conversation = service.create_global_conversation({}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id,
            {
                "content": "只处理已选主角",
                "model_config_id": model,
                "execution_target": {
                    "mode": "standard",
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                },
                "subject_selection": {"expected_input_revision": "0", "subjects": [references[0]]},
            },
            uuid4().hex,
        )
    apply_inputs(task_workspace, accepted)
    graph = bound(task_workspace, accepted)
    scopes = AgentExecutionScopeService(graph)
    root = scopes.root()
    delegate = scope_operation(factory, accepted, root.id, "task")
    with factory() as session:
        call_id = session.get(AgentOperation, delegate).tool_call_id
    child = scopes.child(root.id, call_id)
    for index, status, scope_id, workspace_id in [
        (1, "succeeded", root.id, str(project.active_workspace_id)),
        (2, "failed", root.id, str(project.active_workspace_id)),
        (3, "succeeded", child.id, str(project.active_workspace_id)),
        (4, "succeeded", root.id, "999"),
    ]:
        identifier = scope_operation(
            factory, accepted, scope_id, "workbench__read_standard_workspace"
        )
        with factory.begin() as session:
            session.info["actor"] = task_actor()
            snapshot = freeze_subject(AssistantContextDAO(session), 1, references[index])
            operation = session.get(AgentOperation, identifier)
            operation.status = status
            operation.phase, operation.finished_at = "terminal", utcnow()
            operation.result = {
                "project_id": str(project.id),
                "workspace_id": workspace_id,
                "scope_subjects": [snapshot],
            }
            session.get(AgentToolCall, operation.tool_call_id).status = status
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        scope = assistant_invocation_locked(
            session,
            session.get(AgentConversation, conversation.id),
            task,
            session.get(AgentRun, accepted.run.id),
            session.get(AgentOperation, delegate),
        ).scope
        assert scope.allowed_subjects["subject"] == frozenset(str(item.id) for item in subjects[:2])
        assert not scope.allowed_subjects["workspace"]
        operation = session.get(AgentOperation, delegate)
        operation.status, operation.phase, operation.finished_at = "failed", "terminal", utcnow()
    with factory() as session:
        task_service(session, settings).send_task_message(
            conversation.id,
            {
                "task_id": accepted.task.id,
                "content": "移除选入范围",
                "subject_selection": {"expected_input_revision": "1", "subjects": []},
            },
            uuid4().hex,
        )
    apply_inputs(task_workspace, accepted)
    with factory.begin() as session:
        scope = assistant_invocation_locked(
            session,
            session.get(AgentConversation, conversation.id),
            session.get(AgentTask, accepted.task.id),
            session.get(AgentRun, accepted.run.id),
            session.get(AgentOperation, delegate),
        ).scope
        assert not scope.allowed_subjects["subject"]
        assert not scope.allowed_subjects["workspace"]
