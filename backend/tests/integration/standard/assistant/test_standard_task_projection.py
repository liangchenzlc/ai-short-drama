"""Native selections retain their explicit identity in task and public state projections."""

from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from short_drama.agent.task.state import apply_inputs_locked, read_task
from short_drama.core.config import Settings
from short_drama.core.identity import token_hash
from short_drama.core.time import utcnow
from short_drama.dao.assistant.tasks.task import AgentTaskDAO
from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentTask
from short_drama.domain.identity.accounts.user import UserSession
from short_drama.main import create_app
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace,
    task_service,
)
from tests.support.workbench_fixtures import (
    new_asset,
    new_episode,
    new_shot,
    new_subject,
    new_workbench,
)

pytestmark = pytest.mark.integration
task_workspace = harness_workspace


@pytest.fixture
def selected_native_task(task_workspace):
    factory, settings, model = task_workspace
    with factory() as session:
        service = task_service(session, settings)
        project = new_workbench(session)
        subject = new_subject(session, project, kind="scene", name="native scene")
        asset = new_asset(
            session, project, kind="scene", name="scene variation", subject_id=subject.id
        )
        episode = new_episode(session, project, title="native episode")
        shot = new_shot(session, project, episode, script="native shot")
        drafts = UserCreationDraftService(session)
        asset_settings = drafts.save_for_scope(
            project.id,
            project.active_workspace_id,
            "asset_image",
            asset.id,
            {"input_text": "asset prompt"},
        )
        shot_settings = drafts.save_for_scope(
            project.id,
            project.active_workspace_id,
            "storyboard_image",
            shot.id,
            {"input_text": "shot prompt"},
        )
        episode = EpisodeService(session).get(project.id, project.active_workspace_id, episode.id)
        references = [
            {
                "project_id": str(project.id),
                "workspace_id": str(project.active_workspace_id),
                "source_kind": "project",
                "source_id": str(project.id),
                "kind": kind,
                "id": str(identifier),
                "revision": str(version),
                **(
                    {"episode_id": str(episode.id)}
                    if kind in {"episode", "shot"} or purpose == "storyboard_image"
                    else {}
                ),
                **({"purpose": purpose} if purpose else {}),
            }
            for kind, identifier, version, purpose in (
                ("workspace", project.active_workspace_id, 1, None),
                ("story", project.active_workspace_id, 1, None),
                ("episode", episode.id, episode.row_version, None),
                ("subject", subject.id, subject.row_version, None),
                ("asset", asset.id, asset.row_version, None),
                ("shot", shot.id, shot.row_version, None),
                ("generation_settings", asset.id, asset_settings.row_version, "asset_image"),
                ("generation_settings", shot.id, shot_settings.row_version, "storyboard_image"),
            )
        ]
        conversation = service.create_global_conversation({}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id,
            {
                "content": "Use the explicit native selections",
                "model_config_id": model,
                "execution_target": {
                    "mode": "standard",
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                },
                "subject_selection": {"expected_input_revision": "0", "subjects": references},
            },
            uuid4().hex,
        )
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, task.conversation_id)
        run = session.get(AgentRun, accepted.run.id)
        assert apply_inputs_locked(session, conversation, task, run)
    return factory, accepted, references


@pytest.mark.parametrize("projection", ["task_read", "state_api"])
def test_selected_native_kinds_keep_workspace_episode_and_purpose(selected_native_task, projection):
    factory, accepted, references = selected_native_task
    if projection == "task_read":
        with factory() as session:
            task = AgentTaskDAO(session).projections(
                accepted.task.conversation_id, [accepted.task.id]
            )[0]
            result = read_task(session, task, active_operation=None).model_dump(mode="json")
    else:
        with factory.begin() as session:
            session.add(
                UserSession(
                    id=next_id(),
                    user_id=1,
                    token_hash=token_hash("native-state-cookie"),
                    csrf_hash="hash",
                    expires_at=utcnow() + timedelta(days=1),
                    created_at=utcnow(),
                )
            )
        app = create_app(
            Settings(
                _env_file=None,
                auth_enabled=True,
                agent_enabled=True,
                public_origin="https://testserver",
            )
        )
        app.state.session_factory = factory
        client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
        client.cookies.set("sd_session", "native-state-cookie")
        response = client.get(
            f"/api/v1/assistant/global/conversations/{accepted.task.conversation_id}/state?limit=20"
        )
        assert response.status_code == 200, response.text
        result = response.json()["tasks"][0]
        client.close()
    identity_fields = ("kind", "id", "workspace_id", "episode_id", "purpose")
    expected = {
        (item["kind"], item["id"]): {key: item.get(key) for key in identity_fields}
        for item in references
    }
    actual = {
        (item["kind"], item["id"]): {key: item.get(key) for key in identity_fields}
        for item in result["selected_subjects"]
    }
    assert actual == expected
    assert all(
        item["source_location"]["workspace_id"] == item["workspace_id"]
        for item in result["selected_subjects"]
    )
