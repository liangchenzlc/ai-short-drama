"""Real MySQL JSON filtering and shared consumers; no provider/storage is called."""

from types import SimpleNamespace

import pytest

from short_drama.dao.media.library.assets import MediaAssetDAO
from short_drama.domain import AIGenerationRecord, AsyncTask, MediaAsset, MediaFile
from short_drama.service.base import utcnow
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.batches.batch import GenerationBatchService
from tests.support.model_config import ModelConfigFixture as AIModelConfigService
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench

pytestmark = pytest.mark.integration


def save_history(session, project, config, identifier, source, *, status="succeeded"):
    """Seed immutable task history rather than calling a provider admission path."""
    now = utcnow()
    task = AsyncTask(
        id=identifier,
        project_id=project.id,
        initiated_by=1,
        service_type="text" if source["scene"].startswith("script_") else "image",
        status=status,
        idempotency_key=f"history-{identifier}",
        request_hash="a" * 64,
        created_at=now,
        updated_at=now,
        finished_at=now if status == "succeeded" else None,
    )
    session.add(task)
    session.flush()
    session.add(
        AIGenerationRecord(
            id=identifier,
            task_id=identifier,
            call_no=1,
            config_id=config.id,
            config_snapshot={"name": "Frozen history", "model_key": "m", "provider": "compatible"},
            request_data={"source": source, "display_context": {"label": "Frozen history"}},
            status="succeeded" if status == "succeeded" else "prepared",
            created_at=now,
            updated_at=now,
        )
    )
    session.flush()


@pytest.fixture
def history(db_session):
    project = new_workbench(db_session)
    first = new_episode(db_session, project, script="First")
    second = new_episode(db_session, project, script="Second")
    switched, _ = WorkspaceService(db_session).create_workspace(
        project.id,
        {
            "project_row_version": project.row_version,
            "active_workspace_id": project.active_workspace_id,
            "settings_row_version": 1,
            "archive_current": True,
        },
        idempotency_key="history-workspace",
    )
    third = new_episode(db_session, switched.project, script="Third")
    config = AIModelConfigService(db_session).create(
        {"service_type": "text", "name": "History", "model_key": "m", "provider": "compatible"}
    )
    source = {
        "scene": "script_shots",
        "project_id": str(project.id),
        "workspace_id": str(project.active_workspace_id),
        "episode_id": str(first.id),
        "row_version": "1",
    }
    legacy = {"scene": "script_shots", "project_id": str(project.id), "script_id": str(first.id)}
    sources = [
        source,
        source,
        {**source, "episode_id": str(second.id)},
        {**source, "workspace_id": str(switched.workspace.id), "episode_id": str(third.id)},
        legacy,
        {**source, "scene": "script_rewrite"},
        {**source, "scene": "script_rewrite", "episode_id": str(second.id)},
    ]
    with db_session.begin():
        for identifier, value in enumerate(sources, 101):
            save_history(db_session, project, config, identifier, value)
    return SimpleNamespace(project=project, first=first, second=second, current=switched.project)


def test_mysql_history_filters_workspace_episode_before_paging_and_count(db_session, history):
    service = AIGenerationService(db_session, SimpleNamespace())
    filters = {
        "project_id": history.project.id,
        "workspace_id": history.project.active_workspace_id,
        "episode_id": history.first.id,
        "source_scene": "script_shots",
    }
    first = service.list(limit=1, filters=filters)
    second = service.list(offset=1, limit=1, filters=filters)
    assert first["total"] == second["total"] == 2
    assert [item["generation_id"] for item in first["items"]] == ["102"]
    assert [item["generation_id"] for item in second["items"]] == ["101"]
    assert service.list(offset=2, limit=1, filters=filters)["items"] == []
    assert service.list(filters={**filters, "source_id": history.first.id})["total"] == 2
    assert (
        service.list(filters={**filters, "workspace_id": history.current.active_workspace_id})[
            "total"
        ]
        == 0
    )
    assert service.list(filters={"workspace_id": history.project.active_workspace_id})["total"] == 5
    assert service.list(filters={"episode_id": history.second.id})["total"] == 2
    raw = service.list()
    assert raw["total"] == 7
    assert next(item for item in raw["items"] if item["generation_id"] == "105")["source"] == {
        "scene": "script_shots",
        "project_id": str(history.project.id),
        "script_id": str(history.first.id),
    }


def test_mysql_rewrite_history_source_id_is_the_original_episode(db_session, history):
    result = AIGenerationService(db_session, SimpleNamespace()).list(
        filters={
            "source_scene": "script_rewrite",
            "source_id": history.first.id,
            "workspace_id": history.project.active_workspace_id,
        }
    )
    assert result["total"] == 1
    assert [item["generation_id"] for item in result["items"]] == ["106"]


def test_mysql_media_history_and_batch_availability_keep_asset_shot_filtering(db_session):
    project = new_workbench(db_session)
    episode = new_episode(db_session, project)
    asset = new_asset(db_session, project, name="Lamp", kind="prop")
    shot = new_shot(db_session, project, episode)
    config = AIModelConfigService(db_session).create(
        {"service_type": "image", "name": "History", "model_key": "m", "provider": "compatible"}
    )
    with db_session.begin():
        for identifier, scene, field, target in (
            (201, "asset_image", "asset_id", asset.id),
            (202, "shot_image", "shot_id", shot.id),
        ):
            save_history(
                db_session,
                project,
                config,
                identifier,
                {
                    "scene": scene,
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                    field: str(target),
                },
                status="queued",
            )
            db_session.add(
                MediaFile(
                    id=identifier,
                    project_id=project.id,
                    format_code="image/png",
                    storage_locator=f"minio://history/{identifier}.png",
                    original_name="",
                )
            )
            db_session.flush()
            db_session.add(
                MediaAsset(
                    id=identifier,
                    record_id=identifier,
                    media_id=identifier,
                    output_index=1,
                    media_type="image",
                    name="History",
                )
            )
        db_session.flush()
    with db_session.begin():
        for scene, target, expected in (("asset_image", asset, 201), ("shot_image", shot, 202)):
            rows, total = MediaAssetDAO(db_session).history(
                {"project_id": project.id, "source_scene": scene, "source_id": target.id}, 0, 20
            )
            assert total == 1 and [row[0].id for row in rows] == [expected]
            state, _reason, task_id = GenerationBatchService(
                db_session, SimpleNamespace()
            )._availability(SimpleNamespace(scene=scene, mode="regenerate"), target)
            assert state == "active" and task_id == str(expected)
        assert MediaAssetDAO(db_session).history({}, 0, 20)[1] == 2
