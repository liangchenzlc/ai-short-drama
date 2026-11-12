"""私有执行层与已采用业务作品分开授权；不调用真实供应商。"""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

import short_drama.db.access  # noqa: F401
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import (
    AgentArtifact,
    AIGenerationRecord,
    AsyncTask,
    MediaAsset,
    MediaFile,
    User,
)
from short_drama.domain.identity.audit.models import AuditEvent
from short_drama.service.base import utcnow
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.support.generation_fixtures import config, generation_session
from tests.support.workbench_fixtures import new_episode, new_workbench


def actor(session, user_id):
    session.info["actor"] = SimpleNamespace(user_id=user_id, request_id="candidate-privacy")


def seed(session):
    project = new_workbench(session)
    episode = new_episode(session, project)
    project_id = project.id
    config(session)
    session.info.pop("actor")
    connection = session.connection().connection.driver_connection
    connection.create_function("JSON_OBJECT", 0, lambda: "{}")
    now = utcnow()
    for user_id in (2, 3):
        session.add(
            User(
                id=user_id,
                username=f"member{user_id}",
                display_name="Member",
                email=f"member{user_id}@example.test",
                password_hash="test-only",
                status="active",
                email_verified_at=now,
                created_at=now,
            )
        )
    for index, owner in enumerate((1, 2, None)):
        session.add(
            AsyncTask(
                id=100 + index,
                project_id=project_id,
                initiated_by=owner,
                service_type="text",
                status="succeeded",
                idempotency_key=f"private-{index}",
                request_hash="0" * 64,
                next_action="save",
                created_at=now,
                updated_at=now,
                finished_at=now,
            )
        )
        session.add(
            AIGenerationRecord(
                id=200 + index,
                task_id=100 + index,
                call_no=1,
                config_id=1,
                config_snapshot={"private": "private-model"},
                request_data={
                    "source": {
                        "scene": "script_rewrite",
                        "project_id": str(project_id),
                        "script_id": str(500 + index),
                    }
                },
                response_data={},
                status="succeeded",
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            MediaFile(
                id=300 + index,
                project_id=project_id,
                created_by=owner,
                format_code="image/png",
                storage_locator=f"mock:private:{index}",
            )
        )
        session.add(
            MediaAsset(
                id=400 + index,
                record_id=200 + index,
                output_index=1,
                media_id=300 + index,
                media_type="image",
                name="Candidate",
                created_at=now,
                updated_at=now,
            )
        )
        if owner:
            session.add(
                AuditEvent(
                    id=900 + index,
                    actor_user_id=owner,
                    project_id=project_id,
                    object_type="agent_artifacts",
                    object_id=str(800 + index),
                    action="create",
                    request_id="private-provenance-audit",
                    created_at=now,
                )
            )
            session.add(
                AgentArtifact(
                    id=800 + index,
                    project_id=project_id,
                    tool_call_id=900 + index,
                    result_index=1,
                    kind="text_proposal",
                    workspace_id=project.active_workspace_id,
                    source_content=f"Private proposal {index}",
                    created_by=owner,
                )
            )
    session.commit()
    return project, episode


def test_project_owner_only_sees_own_execution_and_candidates_after_publication():
    with generation_session() as session:
        project, episode = seed(session)
        with session.begin():
            session.get(MediaFile, 300).published_at = utcnow()
        for user_id, offset in ((1, 0), (2, None), (3, None)):
            actor(session, user_id)
            with session.begin():
                for model, base in (
                    (AsyncTask, 100),
                    (AIGenerationRecord, 200),
                    (MediaAsset, 400),
                    (AgentArtifact, 800),
                ):
                    assert list(session.scalars(select(model.id))) == (
                        [] if offset is None else [base + offset]
                    )
                expected_media = {300} if user_id == 1 else set()
                assert set(session.scalars(select(MediaFile.id))) == expected_media
                assert list(
                    session.scalars(
                        select(AuditEvent.id).where(
                            AuditEvent.request_id == "private-provenance-audit"
                        )
                    )
                ) == ([] if offset is None else [900 + offset])
            # Raw proposals never replace the saved Episode body.
            if user_id == 1:
                assert (
                    EpisodeService(session)
                    .get(project.id, project.active_workspace_id, episode.id)
                    .script
                    == ""
                )
            else:
                with pytest.raises(NotFound):
                    EpisodeService(session).get(project.id, project.active_workspace_id, episode.id)


@pytest.mark.parametrize(
    "model,identifier,field,value",
    [
        (AsyncTask, 100, "cancel_requested", 1),
        (AgentArtifact, 800, "source_content", "Stolen candidate"),
        (MediaFile, 300, "original_name", "Stolen media"),
        (AgentArtifact, 800, "status", "rejected"),
    ],
)
def test_cached_private_entities_cannot_be_mutated_by_another_user(model, identifier, field, value):
    with generation_session() as session:
        seed(session)
        entity = session.get(model, identifier)
        session.rollback()
        actor(session, 2)
        with pytest.raises(NotFound), session.begin():
            setattr(entity, field, value)
            session.flush()


def test_published_work_cannot_be_unpublished_and_nonowner_cannot_read_it():
    with generation_session() as session:
        seed(session)
        with session.begin():
            session.get(MediaFile, 300).published_at = utcnow()
        actor(session, 1)
        with pytest.raises(WorkflowError, match="unpublished"), session.begin():
            session.get(MediaFile, 300).published_at = None
            session.flush()
        actor(session, 2)
        with session.begin():
            assert list(session.scalars(select(MediaFile.id))) == []
            assert list(session.scalars(select(AsyncTask.id))) == []
