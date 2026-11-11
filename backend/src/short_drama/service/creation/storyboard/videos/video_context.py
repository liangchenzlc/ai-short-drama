"""Video context is independent of media adoption and image-only settings."""

import hashlib
import json

from sqlalchemy import select

from short_drama.domain import Asset

DEFAULT_VIDEO_SETTINGS = {"resolution": "720p"}
_UNSET = object()


def video_context_hash(
    shot_context_hash,
    reference_media_id,
    *,
    session=None,
    shot=None,
    native_speech=_UNSET,
):
    value = {
        "version": "shot-video-context-v3",
        "input_mode": "omni_reference",
        "shot_context_hash": shot_context_hash,
        "reference_media_id": str(reference_media_id) if reference_media_id else None,
    }
    if native_speech is _UNSET and session is not None and shot is not None:
        from short_drama.service.creation.sound.voices.context import native_context

        native_speech = native_context(session, shot)
    if native_speech is not _UNSET and native_speech is not None:
        value["native_speech"] = native_speech
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def video_references_changed(session, captured, project_id, *, for_update=True):
    for reference in captured.get("video_reference_assets", []):
        statement = select(Asset).where(Asset.id == int(reference["asset_id"]))
        asset = session.scalar(statement.with_for_update() if for_update else statement)
        if (
            asset is None
            or asset.deleted_at is not None
            or asset.project_id != project_id
            or str(asset.media_id) != reference["media_id"]
        ):
            return True
    return False


def video_source_changed(session, captured, shot_hash, shot, image, project_id, *, for_update=True):
    if "generation_context_hash" not in captured:
        return True
    reference = captured["reference_media_id"]
    if captured["reference_tracks_primary"]:
        reference = image.media_id if image else None
    current = video_context_hash(shot_hash, reference, session=session, shot=shot)
    return captured["generation_context_hash"] != current or video_references_changed(
        session, captured, project_id, for_update=for_update
    )
