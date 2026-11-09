"""Expire canvas transfer staging without touching unrelated bucket objects."""

import re
from copy import deepcopy
from datetime import UTC, timedelta

from sqlalchemy import select

from short_drama.domain import AIGenerationRecord, AsyncTask
from short_drama.service.base import utcnow
from short_drama.service.generations.results.transfer import transfer_temp_root
from short_drama.tasks.runtime.state import TERMINAL

PREFIX = "generations/transfers/"
STAGING = re.compile(r"generations/transfers/(\d+)/(\d+)/(\d+)/[0-9a-f]{32}/(?:part|assembled)")


def cleanup_canvas_transfers(factory, storage, settings, *, now=None, apply=False):
    now = now or utcnow()
    cutoff = (now - timedelta(days=1)).replace(tzinfo=UTC)
    removed_local = _cleanup_local(factory, now, apply)
    removed = aborted = 0
    for bucket in {
        settings.minio_image_bucket,
        settings.minio_video_bucket,
        settings.minio_audio_bucket,
    }:
        if not storage.bucket_exists(bucket):
            continue
        for item in storage.iter_objects(bucket, PREFIX):
            if (
                item.last_modified is None
                or item.last_modified >= cutoff
                or not _release_staging(factory, item.object_name, now, apply)
            ):
                continue
            if apply:
                storage.remove(bucket, item.object_name, version_id=item.version_id)
                removed += 1
        for upload in storage.iter_incomplete_uploads(bucket, PREFIX):
            if (
                upload.initiated_time is None
                or upload.initiated_time >= cutoff
                or not upload.upload_id
                or not _release_staging(factory, upload.object_name, now, apply)
            ):
                continue
            if apply:
                storage.abort_incomplete_upload(bucket, upload.object_name, upload.upload_id)
                aborted += 1
    return {
        "removed": removed,
        "aborted": aborted,
        "removed_local": removed_local,
        "applied": apply,
    }


def _cleanup_local(factory, now, apply):
    root = transfer_temp_root()
    if not root.exists() or root.is_symlink():
        return 0
    count = 0
    for path in root.iterdir():
        match = re.fullmatch(r"(\d+)-\d+-\d+-[a-z0-9_]{8}", path.name)
        if (
            not match
            or path.is_symlink()
            or not path.is_dir()
            or path.stat().st_mtime >= (now - timedelta(days=1)).replace(tzinfo=UTC).timestamp()
        ):
            continue
        contents = list(path.iterdir())
        if any(
            item.name != "media" or item.is_symlink() or not item.is_file() for item in contents
        ):
            continue
        with factory.begin() as session:
            task = session.scalar(
                select(AsyncTask).where(AsyncTask.id == int(match[1])).with_for_update()
            )
            if task and (
                task.status not in TERMINAL or task.locked_until and task.locked_until > now
            ):
                continue
        if apply:
            for item in contents:
                item.unlink()
            path.rmdir()
            count += 1
    return count


def _release_staging(factory, key, now, apply):
    match = STAGING.fullmatch(key)
    if not match:
        return False
    task_id, record_id, asset_id = map(int, match.groups())
    with factory.begin() as session:
        task = session.scalar(select(AsyncTask).where(AsyncTask.id == task_id).with_for_update())
        if task is None:
            return True
        if task.status not in TERMINAL or task.locked_until and task.locked_until > now:
            return False
        if task.status != "succeeded" and task.updated_at > now - timedelta(days=7):
            return False
        record = session.get(AIGenerationRecord, record_id)
        if record is None or record.task_id != task.id:
            return True
        data = deepcopy(record.response_data or {})
        entry = next(
            (
                item
                for item in data.get("media_manifest", [])
                if item.get("asset_id") == str(asset_id)
            ),
            None,
        )
        if entry and entry.get("transfer") and apply:
            if entry.get("saved"):
                transfer = entry["transfer"]
                entry["transfer"] = {
                    key: transfer.get(key)
                    for key in ("phase", "downloaded_bytes", "uploaded_bytes", "total_bytes")
                }
            else:
                entry.pop("transfer", None)
            record.response_data = data
            record.updated_at = now
        return True
