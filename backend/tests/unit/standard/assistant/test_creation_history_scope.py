"""Retired creation commands cannot turn retained assistant history into new writes."""

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from short_drama.agent.tools.registry import TOOL_SPECS, available_specs
from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import AgentArtifact, AIGenerationRecord, Asset, AsyncTask, Project
from short_drama.domain.assistant.conversations.models import AgentConversation, AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall, AgentTurn
from short_drama.domain.assistant.execution.scope import AgentExecutionScope
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.service.ai_config.management.models import AIModelConfigService
from short_drama.service.assistant.operations.artifact import AgentArtifactService
from short_drama.service.assistant.operations.script_read import bound_document
from short_drama.service.assistant.operations.standard import AssistantStandardService
from short_drama.service.assistant.tasks.task import AssistantTaskService
from short_drama.service.base import utcnow
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
from short_drama.service.projects.management.project import ProjectService
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_asset, new_episode, new_workbench


@pytest.fixture
def session():
    with generation_session() as session:
        yield session


def assistant_history(
    session,
    project,
    *,
    workspace_id=None,
    episode_id=None,
    tool_name="runtime__propose_script_patch",
    changes=None,
    project_bound=True,
):
    """Seed immutable history; this never exercises a retired creation command."""
    model = AIModelConfigService(session).create(
        {"service_type": "text", "name": "History", "provider": "compatible", "model_key": "m"}
    )
    now = utcnow()
    with session.begin():
        conversation = AgentConversation(
            id=10,
            owner_user_id=1,
            project_id=project.id if project_bound else None,
            title="原始对话",
            scope_version=3,
        )
        task = AgentTask(
            id=11,
            conversation_id=10,
            goal="原始目标",
            status="succeeded",
            execution_target={"project_id": str(project.id), "mode": project.workspace_mode},
        )
        message = AgentMessage(
            id=12, conversation_id=10, task_id=11, seq=1, role="user", content="保留这条消息"
        )
        run = AgentRun(
            id=13,
            conversation_id=10,
            task_id=11,
            trigger_message_id=12,
            initiated_by=1,
            model_config_id=model.id,
            status="succeeded",
            finished_at=now,
            created_at=now,
            updated_at=now,
        )
        scope = AgentExecutionScope(id=14, owner_user_id=1, run_id=13, scope_key="root")
        turn = AgentTurn(id=15, run_id=13, scope_id=14, turn_no=1)
        call = AgentToolCall(
            id=16,
            run_id=13,
            scope_id=14,
            turn_id=15,
            call_index=1,
            provider_call_id="original",
            tool_name=tool_name,
            arguments_hash="a" * 64,
            idempotency_key="b" * 64,
        )
        operation = AgentOperation(
            id=17,
            task_id=11,
            run_id=13,
            scope_id=14,
            tool_call_id=16,
            tool_name=call.tool_name,
            plan_revision=1,
            input_revision=1,
            payload_hash="c" * 64,
            arguments={},
            status="succeeded",
            phase="terminal",
            finished_at=now,
            created_at=now,
            updated_at=now,
            result={"project_id": str(project.id)},
            result_refs=[],
            changes=changes
            if changes is not None
            else [
                {
                    "id": "17",
                    "kind": "script_proposal",
                    "project_id": str(project.id),
                    "script_id": None,
                    "content_version": "1",
                    "start": 0,
                    "end": 0,
                    "before": {"content": ""},
                    "after": {"content": "原始候选正文"},
                }
            ],
        )
        for row in (conversation, task, message, run, scope, turn, call, operation):
            session.add(row)
            session.flush()
        artifact = AgentArtifact(
            id=18,
            project_id=project.id,
            tool_call_id=16,
            result_index=99,
            kind="text_proposal",
            source_content="原始候选正文",
            created_by=1,
            source_snapshot={
                "project_id": str(project.id),
                "workspace_id": str(workspace_id) if workspace_id is not None else None,
                "episode_id": str(episode_id) if episode_id is not None else None,
                "source_row_version": "1",
            },
        )
        artifact.workspace_id = workspace_id
        artifact.episode_id = episode_id
        if project_bound:
            session.add(artifact)
            session.flush()
        else:
            artifact = None
    return SimpleNamespace(
        **{
            name: SimpleNamespace(id=row.id)
            for name, row in {
                "conversation": conversation,
                "task": task,
                "operation": operation,
                "artifact": artifact,
                "message": message,
                "run": run,
                "call": call,
            }.items()
            if row is not None
        }
    )


def switch_workspace(session, project, *, archive=True):
    return WorkspaceService(session).create_workspace(
        project.id,
        {
            "project_row_version": project.row_version,
            "active_workspace_id": project.active_workspace_id,
            "settings_row_version": 1,
            "archive_current": archive,
        },
        idempotency_key="history-switch",
    )[0]


def test_standard_tool_pool_keeps_history_memory_and_media_without_legacy_commands():
    names = {
        spec.name
        for spec in available_specs(
            SimpleNamespace(execution_target={"mode": "standard", "project_id": "1"}),
            media_enabled=True,
        )
    }
    assert not names.intersection(
        {
            "workbench__apply_standard_patch",
            "workbench__read_current_script",
            "workbench__read_storyboard",
            "runtime__propose_script_patch",
        }
    )
    assert not {spec.name for spec in TOOL_SPECS if spec.expose_mcp}.intersection(
        {
            "workbench__apply_standard_patch",
            "workbench__read_current_script",
            "workbench__read_storyboard",
        }
    )
    assert {
        "runtime__read_conversation_history",
        "runtime__read_memory",
        "runtime__remember_memory",
        "workbench__submit_generation_batch",
    } <= names


def test_new_mcp_token_never_grants_a_retired_creation_tool():
    from short_drama.schemas.identity.accounts.mcp_token import McpTokenCreate
    from short_drama.service.identity.accounts.mcp_token import granted_tools

    names = set(
        granted_tools(
            McpTokenCreate(name="external", workbench_enabled=True, media_generation_enabled=True)
        )
    )
    assert names <= {spec.name for spec in TOOL_SPECS if spec.expose_mcp}
    assert {
        "workbench__apply_canvas_patch",
        "workbench__set_image_group_primary",
        "workbench__submit_generation_batch",
    } <= names


def test_describe_target_keeps_media_context_without_old_project_body_tokens(session):
    from short_drama.agent.runtime.read_tools import _describe
    from short_drama.schemas.assistant.operations.tool_inputs import DescribeTarget

    project = new_workbench(session)
    history = assistant_history(session, project, workspace_id=project.active_workspace_id)
    with session.begin():
        result = _describe(
            session,
            session.get(AgentConversation, history.conversation.id),
            session.get(AgentTask, history.task.id),
            session.get(AgentOperation, history.operation.id),
            DescribeTarget(),
        )
    assert result["target"] == {"project_id": str(project.id), "mode": "standard"}
    assert result["image_models"][0:1] == []
    assert not {"content_version", "storyboard_version"}.intersection(result)


def test_retired_standard_batch_checks_project_then_cannot_create_or_update(session):
    project = new_workbench(session)
    asset = new_asset(session, project, name="原资产", kind="character")
    patch = {
        "actions": [
            {
                "action": "create_asset",
                "key": "new",
                "values": {"name": "不可新建", "kind": "scene"},
            },
            {
                "action": "update_asset",
                "asset": str(asset.id),
                "patch": {"row_version": asset.row_version, "name": "不可覆盖"},
            },
        ]
    }
    service = AssistantStandardService(session)
    with session.begin(), pytest.raises(NotFound):
        service.apply_locked(
            999, patch, owner_user_id=1, operation_id=101, allowed_asset_ids=[asset.id]
        )
    with session.begin(), pytest.raises(WorkflowError) as caught:
        service.apply_locked(
            project.id, patch, owner_user_id=1, operation_id=101, allowed_asset_ids=[asset.id]
        )
    assert caught.value.code == "assistant_creation_tools_deferred"
    with session.begin():
        rows = session.scalars(select(Asset).where(Asset.project_id == project.id)).all()
        assert [(row.id, row.name, row.row_version) for row in rows] == [
            (asset.id, "原资产", asset.row_version)
        ]


def test_old_script_reference_is_explicitly_unavailable_after_project_check(session):
    project = new_workbench(session)
    reference = {"project_id": str(project.id), "script_id": None, "content_version": "1"}
    with session.begin(), pytest.raises(WorkflowError) as caught:
        bound_document(session, {"project_id": str(project.id), "mode": "standard"}, reference)
    assert caught.value.code == "assistant_creation_tools_deferred"
    with session.begin(), pytest.raises(NotFound):
        bound_document(
            session, {"project_id": "999", "mode": "standard"}, {**reference, "project_id": "999"}
        )


def test_history_reads_keep_content_and_stable_scope_but_cannot_adopt(session):
    project = new_workbench(session)
    episode = new_episode(session, project, title="原分集", script="已保存正文")
    history = assistant_history(
        session, project, workspace_id=project.active_workspace_id, episode_id=episode.id
    )
    service = AgentArtifactService(session)
    read = service.get(project.id, history.artifact.id)
    assert read["content"] == "原始候选正文"
    assert read.get("workspace_id") == str(project.active_workspace_id)
    assert read.get("episode_id") == str(episode.id)
    with pytest.raises(WorkflowError) as caught:
        service.adopt(project.id, history.artifact.id, {"row_version": 1, "content_version": 1})
    assert caught.value.code == "assistant_creation_tools_deferred"
    tasks = AssistantTaskService(session, SimpleNamespace(agent_enabled=True))
    assert tasks.script_proposal(history.operation.id)["after"] == "原始候选正文"
    with pytest.raises(WorkflowError) as caught:
        tasks.apply_script_proposal(history.operation.id, {"content_version": 1})
    assert caught.value.code == "assistant_creation_tools_deferred"
    with session.begin():
        assert session.get(AgentMessage, history.message.id).content == "保留这条消息"
        assert session.get(Project, project.id).active_workspace_id == project.active_workspace_id


def test_archived_candidate_is_readable_but_adoption_conflicts(session):
    project = new_workbench(session)
    history = assistant_history(session, project, workspace_id=project.active_workspace_id)
    switch_workspace(session, project)
    service = AgentArtifactService(session)
    assert service.get(project.id, history.artifact.id)["content"] == "原始候选正文"
    with pytest.raises(WorkflowError) as caught:
        service.adopt(project.id, history.artifact.id, {"row_version": 1, "content_version": 1})
    assert caught.value.code == "workspace_archived"


def test_discarded_candidate_is_hidden_without_deleting_raw_message(session):
    project = new_workbench(session)
    history = assistant_history(session, project, workspace_id=project.active_workspace_id)
    switch_workspace(session, project, archive=False)
    service = AgentArtifactService(session)
    assert service.list(project.id)["items"] == []
    with pytest.raises(NotFound):
        service.get(project.id, history.artifact.id)
    with pytest.raises(NotFound):
        service.adopt(project.id, history.artifact.id, {"row_version": 1, "content_version": 1})
    with session.begin():
        assert session.get(AgentMessage, history.message.id).content == "保留这条消息"


def test_unscoped_standard_candidate_cannot_be_created(session):
    project = new_workbench(session)
    with pytest.raises(WorkflowError) as caught:
        assistant_history(session, project)
    assert caught.value.code == "assistant_artifact_scope"


def test_canvas_history_keeps_its_legitimate_null_workspace_scope(session):
    project = ProjectService(session).create_project(
        {"name": "原画布", "workspace_mode": "infinite_canvas"}, idempotency_key="canvas-history"
    )
    history = assistant_history(session, project)
    read = AgentArtifactService(session).get(project.id, history.artifact.id)
    assert read["workspace_id"] is None and read["episode_id"] is None
    assert read["content"] == "原始候选正文"
    names = {
        spec.name
        for spec in available_specs(
            SimpleNamespace(
                execution_target={"mode": "infinite_canvas", "project_id": str(project.id)}
            ),
            media_enabled=True,
        )
    }
    assert {"workbench__apply_canvas_patch", "workbench__submit_generation_batch"} <= names


def test_retired_standard_receipt_is_readable_but_cannot_be_undone(session):
    project = new_workbench(session)
    asset = new_asset(session, project, name="保留资产", kind="character")
    with session.begin():
        row = session.get(Asset, asset.id)
        after = {
            "name": "保留资产",
            "kind": "character",
            "position": 1,
            "row_version": "1",
            "deleted": False,
            "subject_id": None,
            "media_state": {"media_id": None, "voice_version": "0"},
            "current_version_id": str(row.current_version_id),
        }
    history = assistant_history(
        session,
        project,
        workspace_id=project.active_workspace_id,
        tool_name="workbench__apply_standard_patch",
        changes=[{"kind": "asset", "id": str(asset.id), "before": None, "after": after}],
    )
    tasks = AssistantTaskService(session, SimpleNamespace(agent_enabled=True))
    preview = tasks.undo_preview(history.operation.id)
    assert len(preview.items) == 1 and not preview.items[0].allowed
    assert "延期" in preview.items[0].reason
    with pytest.raises(WorkflowError) as caught:
        tasks.undo_batch(
            history.operation.id,
            {"preview_hash": preview.preview_hash, "selected_keys": [f"asset:{asset.id}"]},
            "old-undo",
        )
    assert caught.value.code == "assistant_undo_conflict"
    with session.begin():
        assert session.get(Asset, asset.id).deleted_at is None
        assert session.get(AgentOperation, history.operation.id).changes[0]["after"] == after


def late_native_history(session, project):
    history = assistant_history(session, project, workspace_id=project.active_workspace_id)
    now = utcnow()
    with session.begin():
        task = AsyncTask(
            id=21,
            project_id=project.id,
            initiated_by=1,
            service_type="text",
            status="succeeded",
            idempotency_key="old-native",
            request_hash="d" * 64,
            created_at=now,
            updated_at=now,
            finished_at=now,
        )
        session.add(task)
        session.flush()
        run = session.get(AgentRun, history.run.id)
        source = {
            "project_id": str(project.id),
            "content_version": 1,
            "storyboard_version": 1,
            "project_row_version": 1,
        }
        run.checkpoint = {
            "authorization": {
                "steps": [
                    {
                        "id": "original-step",
                        "source": source,
                        "target_kind": "project",
                        "target_id": str(project.id),
                    }
                ]
            }
        }
        record = AIGenerationRecord(
            id=22,
            task_id=task.id,
            call_no=1,
            config_id=run.model_config_id,
            config_snapshot={"name": "Original model"},
            request_data={"source": source},
            status="succeeded",
            text_content="真实供应商成功原文",
            created_at=now,
            updated_at=now,
            finished_at=now,
        )
        session.add(record)
        session.flush()
        call = session.get(AgentToolCall, history.call.id)
        call.generation_task_id = task.id
        call.status = "waiting_generation"
        call.result = {"settled": False, "kind": "storyboard", "step_id": "original-step"}
    return history


@pytest.mark.parametrize("archive", [True, False])
def test_late_native_success_stays_raw_and_does_not_create_candidates(session, archive):
    from short_drama.agent.native.tasks import collect_native_results

    project = new_workbench(session)
    history = late_native_history(session, project)
    current = switch_workspace(session, project, archive=archive)
    factory = sessionmaker(session.get_bind(), expire_on_commit=False)
    assert collect_native_results(factory, Settings(_env_file=None)) == 1
    assert collect_native_results(factory, Settings(_env_file=None)) == 0
    session.expire_all()
    with session.begin():
        assert session.get(AsyncTask, 21).status == "succeeded"
        assert session.get(AIGenerationRecord, 22).text_content == "真实供应商成功原文"
        call = session.get(AgentToolCall, history.call.id)
        assert call.status == "succeeded" and call.result["status"] == "succeeded"
        assert call.result["settled"] and call.result["artifact_ids"] == []
        assert session.get(Project, project.id).active_workspace_id == current.workspace.id
        assert session.get(AgentMessage, history.message.id).content == "保留这条消息"
    with factory() as raw_history:
        assert raw_history.scalar(select(func.count()).select_from(AgentArtifact)) == 1
