from types import SimpleNamespace

import pytest
from sqlalchemy import select

from tests.support.generation_fixtures import config, generation_session, settings


def test_rename_requires_current_version():
    from short_drama.core.exceptions import Conflict
    from short_drama.domain import AIGenerationRecord, MediaAsset, MediaFile
    from short_drama.service.base import utcnow
    from short_drama.service.generations.admission.generation import AIGenerationService
    from short_drama.service.media.library.assets import MediaAssetService

    with generation_session() as session:
        config(session)
        AIGenerationService(session, settings).create(
            "image", {"input": {"prompt": "rain"}}, "rename"
        )
        record = session.scalar(select(AIGenerationRecord))
        now = utcnow()
        session.add(
            MediaFile(
                id=101,
                format_code="image/png",
                storage_locator="minio://images/1.png",
                original_name="",
            )
        )
        session.add(
            MediaAsset(
                id=201,
                record_id=record.id,
                output_index=1,
                media_id=101,
                media_type="image",
                name="Old",
                row_version=1,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
        storage = SimpleNamespace(presigned_get=lambda *_: "https://signed.example/1")
        configured = SimpleNamespace(
            minio_image_bucket="images",
            minio_video_bucket="videos",
            minio_audio_bucket="audio",
            minio_presign_expiry=300,
        )
        assets = MediaAssetService(session, configured, storage)
        assert assets.rename(201, {"name": "New", "row_version": "1"})["row_version"] == "2"
        with pytest.raises(Conflict):
            assets.rename(201, {"name": "Lost", "row_version": "1"})
        assert assets.detail(201)["name"] == "New"


@pytest.mark.parametrize("actual_ms", [None, 6500])
def test_video_apply_preserves_file_milliseconds_without_copying_provider_parameters(actual_ms):
    from short_drama.domain import AIGenerationRecord, MediaAsset, MediaFile, ShotVideo
    from short_drama.service.base import utcnow
    from short_drama.service.generations.admission.generation import AIGenerationService
    from short_drama.service.media.library.assets import MediaAssetService
    from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench

    with generation_session() as session:
        config(session, "video")
        project = new_workbench(session)
        episode = new_episode(session, project)
        shot = new_shot(session, project, episode)
        AIGenerationService(session, settings).create(
            "video",
            {
                "project_id": str(project.id),
                "input": {"prompt": "rain"},
                "parameters": {"resolution": "720p", "duration_ms": 6000},
            },
            "duration",
        )
        record = session.scalar(select(AIGenerationRecord))
        # Provider fields carry different units/semantics than the business request.
        record.request_data = {
            **record.request_data,
            "resolved_parameters": {"duration": 6, "resolution": "provider-resolution"},
        }
        now = utcnow()
        session.add(
            MediaFile(
                id=101,
                project_id=project.id,
                format_code="video/mp4",
                storage_locator="minio://videos/1.mp4",
                original_name="",
                duration_ms=actual_ms,
            )
        )
        session.add(
            MediaAsset(
                id=201,
                record_id=record.id,
                output_index=1,
                media_id=101,
                media_type="video",
                name="Video",
                row_version=1,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
        from short_drama.service.creation.storyboard.management.storyboard import (
            ProjectStoryboardService,
        )

        current = (
            ProjectStoryboardService(session)
            .get(project.id, project.active_workspace_id, episode.id, shot.id)
            .model_dump(mode="json")
        )
        body = {
            "target": {"type": "shot_video", "id": str(shot.id)},
            "expected_media_id": None,
            "expected_row_version": current["row_version"],
            "expected_context_hash": current["video_context_hash"],
            "acknowledge_stale_source": True,
        }
        MediaAssetService(session, settings, None).apply(201, body)
        confirmed = session.scalar(select(ShotVideo))
        assert confirmed.media_id == 101 and confirmed.active_slot == 1
        assert session.get(MediaFile, 101).duration_ms == actual_ms
        assert record.request_data["parameters"]["duration_ms"] == 6000
        assert record.request_data["resolved_parameters"]["duration"] == 6
