"""Real MySQL ownership and history checks; no provider or object store is called."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from short_drama.agent.native.tasks import collect_native_results
from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import AgentArtifact, AIGenerationRecord, AsyncTask, Project
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.service.assistant.memory.memory import AgentMemoryService
from short_drama.service.assistant.operations.artifact import AgentArtifactService
from short_drama.service.projects.management.project import ProjectService
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench
from tests.unit.standard.assistant.test_creation_history_scope import (
    assistant_history,
    late_native_history,
    switch_workspace,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("archive", [True, False])
def test_mysql_history_reads_original_scope_and_keeps_account_memory(db_session, archive):
    project = new_workbench(db_session)
    episode = new_episode(db_session, project, script="原分集正文")
    history = assistant_history(
        db_session, project, workspace_id=project.active_workspace_id, episode_id=episode.id
    )
    memories = AgentMemoryService(db_session)
    memory = memories.create_item(
        {"kind": "preference", "memory_key": "对白", "title": "对白", "content": "保留记忆"},
        "preserved-memory",
    )
    switch_workspace(db_session, project, archive=archive)
    artifacts = AgentArtifactService(db_session)
    if archive:
        result = artifacts.get(project.id, history.artifact.id)
        assert result["workspace_id"] == str(project.active_workspace_id)
        assert result["episode_id"] == str(episode.id)
        assert result["content"] == "原始候选正文"
        with pytest.raises(WorkflowError) as caught:
            artifacts.adopt(
                project.id, history.artifact.id, {"row_version": 1, "content_version": 1}
            )
        assert caught.value.code == "workspace_archived"
    else:
        assert artifacts.list(project.id)["items"] == []
        with pytest.raises(NotFound):
            artifacts.get(project.id, history.artifact.id)
        with pytest.raises(NotFound):
            artifacts.adopt(
                project.id, history.artifact.id, {"row_version": 1, "content_version": 1}
            )
    assert memories.get_item(memory.id).content == "保留记忆"
    with db_session.get_bind().connect() as raw:
        assert (
            raw.scalar(select(AgentMessage.content).where(AgentMessage.id == history.message.id))
            == "保留这条消息"
        )
        assert raw.scalar(select(func.count()).select_from(AgentArtifact)) == 1


@pytest.mark.parametrize("scope", ["workspace", "episode", "asset", "shot"])
def test_mysql_composite_artifact_foreign_keys_reject_cross_workspace_targets(db_session, scope):
    project = new_workbench(db_session)
    episode = new_episode(db_session, project)
    asset = new_asset(db_session, project, name="原资产", kind="prop")
    shot = new_shot(db_session, project, episode, title="原镜头")
    history = assistant_history(db_session, project, workspace_id=project.active_workspace_id)
    table = AgentArtifact.__table__
    with db_session.get_bind().connect() as raw:
        values = dict(
            raw.execute(select(table).where(table.c.id == history.artifact.id)).mappings().one()
        )
    current = switch_workspace(db_session, project)
    current_episode = new_episode(db_session, current.project)
    values.update(id=101, result_index=100, workspace_id=current.workspace.id)
    if scope == "workspace":
        values["workspace_id"] = new_workbench(db_session).active_workspace_id
    elif scope == "episode":
        values["episode_id"] = episode.id
    elif scope == "asset":
        values["target_asset_id"] = asset.id
    else:
        values.update(episode_id=current_episode.id, target_shot_id=shot.id)
    constraint = {
        "workspace": "fk_agent_artifacts_workspace",
        "episode": "fk_agent_artifacts_episode",
        "asset": "fk_agent_artifacts_asset_workspace",
        "shot": "fk_agent_artifacts_shot_workspace",
    }[scope]
    with pytest.raises(IntegrityError) as caught, db_session.get_bind().begin() as raw:
        raw.execute(table.insert().values(**values))
    assert constraint in str(caught.value.orig)


def test_mysql_canvas_artifact_keeps_nullable_workspace_ownership(db_session):
    project = ProjectService(db_session).create_project(
        {"name": "画布历史", "workspace_mode": "infinite_canvas"}, idempotency_key="canvas-history"
    )
    history = assistant_history(db_session, project)
    artifact = AgentArtifactService(db_session).get(project.id, history.artifact.id)
    assert artifact["workspace_id"] is None and artifact["episode_id"] is None
    assert artifact["content"] == "原始候选正文"


@pytest.mark.parametrize("change", ["archive", "discard", "delete"])
def test_mysql_late_native_success_only_settles_original_raw_history(db_session, change):
    project = new_workbench(db_session)
    history = late_native_history(db_session, project)
    if change == "delete":
        ProjectService(db_session).delete_project(project.id, project.row_version)
        current_workspace = project.active_workspace_id
    else:
        current_workspace = switch_workspace(
            db_session, project, archive=change == "archive"
        ).workspace.id
    factory = sessionmaker(db_session.get_bind(), expire_on_commit=False)
    assert collect_native_results(factory, Settings(_env_file=None)) == 1
    assert collect_native_results(factory, Settings(_env_file=None)) == 0
    with factory() as history_session:
        assert history_session.get(AsyncTask, 21).status == "succeeded"
        assert history_session.get(AIGenerationRecord, 22).text_content == "真实供应商成功原文"
        call = history_session.get(AgentToolCall, history.call.id)
        assert call.status == "succeeded" and call.result["status"] == "succeeded"
        assert call.result["settled"] and call.result["artifact_ids"] == []
        assert history_session.get(Project, project.id).active_workspace_id == current_workspace
        assert history_session.get(AgentMessage, history.message.id).content == "保留这条消息"
        assert history_session.scalar(select(func.count()).select_from(AgentArtifact)) == 1
