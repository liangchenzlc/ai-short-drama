"""Saved provider files and real media domains for retained-receipt tests."""

from short_drama.dao.base import BaseDAO
from short_drama.domain import MediaAsset, MediaFile, Project, ShotScript
from short_drama.service.base import utcnow
from short_drama.service.creation.storyboard.videos.video import ShotVideoService
from short_drama.service.creation.storyboard.videos.video_admission import _video_state


def saved_media(session, project, kind="video", *, record_id=None, output_index=1):
    now = utcnow()
    media = BaseDAO(session, MediaFile).create(
        {
            "project_id": project.id,
            "created_by": 1,
            "format_code": f"{kind}/{'mp4' if kind == 'video' else 'png'}",
            "storage_locator": f"minio://test/{kind}-{utcnow().timestamp()}",
            "original_name": "原始供应商结果",
            "duration_ms": 4321 if kind == "video" else None,
            "created_at": now,
            "updated_at": now,
        }
    )
    asset = BaseDAO(session, MediaAsset).create(
        {
            "record_id": record_id,
            "output_index": output_index,
            "media_id": media.id,
            "media_type": kind,
            "name": "原始供应商结果",
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
    )
    return media, asset


def selected_video_change(session, project, shot, *, previous=True):
    """Use real history registration/selection, including the optional initial slot."""
    with session.begin():
        session.get(Project, project.id, with_for_update=True)
        row = session.get(ShotScript, shot.id)
        native = ShotVideoService(session)
        if previous:
            media, _asset = saved_media(session, project)
            old = native.record_result_locked(row, media.id)
            native.select_current_locked(row, old.id, row_version=row.row_version)
        before = _video_state(session, row)
        media, _asset = saved_media(session, project)
        current = native.record_result_locked(row, media.id)
        native.select_current_locked(row, current.id, row_version=row.row_version)
        return {
            "kind": "shot",
            "id": str(row.id),
            "media_role": "video",
            "before": before,
            "after": _video_state(session, row),
        }
