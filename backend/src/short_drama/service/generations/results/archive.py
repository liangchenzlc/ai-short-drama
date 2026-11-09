"""归档媒体并回填标准图片组；画布与视频保留各自的应用流程。"""

import base64
import hashlib
import time
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select

from short_drama.ai import GenerationError
from short_drama.ai.adapters.runninghub.adapters import (
    RUNNINGHUB_ADAPTERS,
    RUNNINGHUB_VIDEO,
    runninghub_output_kind,
)
from short_drama.ai.gateway.canvas_credentials import decode_canvas_credentials
from short_drama.core.crypto import KeyCipher
from short_drama.core.exceptions import NotFound
from short_drama.dao.creation.assets.images.image_candidate import AssetImageCandidateDAO
from short_drama.dao.generations.runtime.lifecycle import LeaseLost, owned_task
from short_drama.domain import AIGenerationRecord, Asset, AsyncTask, MediaAsset, MediaFile
from short_drama.service.base import utcnow
from short_drama.service.generations.runtime.access import lock_resource_project
from short_drama.storage.models import ObjectLocation
from short_drama.utils.snowflake import next_id

MAX_MEDIA_BYTES = {"image": 50 * 1024**2, "video": 1024**3, "audio": 100 * 1024**2}


def inspect_media(data, kind):
    return inspect_media_stream(BytesIO(data), len(data), kind)


def inspect_media_stream(stream, size, kind):
    if not size or size > MAX_MEDIA_BYTES[kind]:
        raise ValueError("Media exceeds size limit or is empty")
    if kind == "image":
        try:
            with Image.open(stream) as image:
                width, height = image.size
                fmt = image.format
                if fmt not in {"PNG", "JPEG", "WEBP", "GIF", "AVIF"}:
                    raise ValueError("Unsupported image format")
                image.verify()
                return {
                    "mime": Image.MIME.get(fmt, f"image/{fmt.lower()}"),
                    "ext": "jpg" if fmt == "JPEG" else fmt.lower(),
                    "width": width,
                    "height": height,
                }
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise ValueError("Invalid image") from error
    header = stream.read(12)
    if len(header) >= 12 and header[4:8] == b"ftyp":
        return {"mime": "video/mp4", "ext": "mp4"}
    if header.startswith(b"\x1aE\xdf\xa3"):
        return {"mime": "video/webm", "ext": "webm"}
    raise ValueError("Unsupported video container")


class GenerationArchive:
    @staticmethod
    def _attach_image_result(session, task, record, media_id, output_index):
        if (record.request_data.get("source") or {}).get("scene") == "image_operation":
            from short_drama.service.media.image_tools.operations import ImageOperationService

            ImageOperationService(session).attach(task, record, media_id)
        else:
            from short_drama.service.media.image_groups.groups import ImageGroupService

            ImageGroupService(session).attach(task, record, media_id, output_index)

    def __init__(self, factory, settings, gateway, storage):
        self.factory, self.settings = factory, settings
        self.gateway, self.storage = gateway, storage

    def _cipher(self):
        return KeyCipher(
            self.settings.encryption_key.get_secret_value()
            if self.settings.encryption_key
            else None
        )

    def _processed(self, record, data):
        if (record.request_data.get("source_snapshot") or {}).get(
            "operation_type"
        ) == "emotion" and (record.request_data.get("source") or {}).get(
            "scene"
        ) == "image_operation":
            from short_drama.service.media.image_tools.operations import ImageOperationService

            with self.factory() as session:
                return ImageOperationService(session, self.settings, self.storage).composite(
                    record, data
                )
        return data

    def prepare(self, task, record, outputs, *, asset_ids=None):
        """Build recoverable identities BEFORE any object write, without storing inline bytes."""
        manifest = []
        for index, output in enumerate(outputs, start=1):
            output_index = output.get("output_index", index)
            if (
                type(output_index) is not int
                or output_index < 1
                or any(item["output_index"] == output_index for item in manifest)
            ):
                raise GenerationError("invalid_response", accepted_unknown=True)
            entry = {
                "output_index": output_index,
                "asset_id": (asset_ids or {}).get(output_index) or str(next_id()),
                "media_type": output.get("media_type", task.service_type)
                if record.adapter in RUNNINGHUB_ADAPTERS
                else task.service_type,
            }
            if output.get("url"):
                entry["source_cipher"] = self._cipher().encrypt(output["url"])
            elif output.get("base64"):
                if record.adapter == "dashscope_voice_design.v1":
                    # Durably store the bounded preview BEFORE any object write. A restart
                    # restores the original bytes and never creates another remote voice.
                    entry["inline_cipher"] = self._cipher().encrypt(output["base64"])
                    manifest.append(entry)
                    continue
                try:
                    data = self._processed(
                        record, base64.b64decode(output["base64"], validate=True)
                    )
                    entry.update(self._describe(task.id, record.id, entry, data))
                except Exception:
                    # The provider has completed; no fresh model request is safe here.
                    entry["save_error"] = {
                        "code": "result_unavailable",
                        "message": "内联媒体未能持久保存，不能自动重新生成",
                    }
            else:
                entry["save_error"] = {"code": "missing_output", "message": "供应商未返回可用文件"}
            manifest.append(entry)
        return manifest

    def stage_inline(self, task, record, outputs, manifest, still_owned):
        for output, entry in zip(outputs, manifest, strict=True):
            if not output.get("base64") or not entry.get("locator"):
                continue
            data = self._processed(record, base64.b64decode(output["base64"], validate=True))
            for attempt in range(3):
                if not still_owned():
                    raise LeaseLost()
                try:
                    self._store(task.id, record.id, entry, data)
                    break
                except Exception:
                    if attempt < 2:
                        time.sleep(attempt + 1)
            # A failed PUT can have succeeded remotely. save will stat the durable locator;
            # it never repeats generation and never hands another worker a local path.

    def _describe(self, task_id, record_id, entry, data):
        if entry["media_type"] == "audio":
            from pathlib import Path
            from tempfile import TemporaryDirectory

            from short_drama.service.media.processing.audio import inspect_audio

            with self.factory() as session:
                record = session.get(AIGenerationRecord, record_id)
                canvas_audio = record is not None and "canvas_request" in record.request_data
                audio_format = (
                    (record.request_data.get("canvas_parameters") or {}).get("format")
                    if canvas_audio
                    else None
                )
            if audio_format == "pcm":
                if not data or len(data) > MAX_MEDIA_BYTES["audio"]:
                    raise ValueError("Media exceeds size limit or is empty")
                # 固定源保留无头PCM原字节；没有采样参数时不能推算时长或改封装。
                meta = {"mime": "audio/pcm", "ext": "pcm"}
            else:
                with TemporaryDirectory() as directory:
                    path = Path(directory) / "speech.media"
                    path.write_bytes(data)
                    meta = inspect_audio(path, self.settings, canvas_formats=canvas_audio)
        else:
            meta = inspect_media(data, entry["media_type"])
        if entry["media_type"] == "video":
            with self.factory() as session:
                record = session.get(AIGenerationRecord, record_id)
                native = (record.request_data.get("source_snapshot") or {}).get("native_speech")
                canvas_video = "canvas_request" in record.request_data
                assistant_video = record.config_snapshot.get("assistant_managed") is True
            if canvas_video or assistant_video:
                from short_drama.service.canvas.resources.resource_io import probe_resource

                meta.update(probe_resource(BytesIO(data), "video", self.settings))
            if native is not None:
                from short_drama.service.creation.storyboard.videos.native_media import (
                    inspect_native_video,
                )

                quality = inspect_native_video(data, self.settings, bool(native["lines"]))
                meta.update(
                    duration_ms=quality["duration_ms"],
                    width=quality["width"],
                    height=quality["height"],
                    video_metadata=quality,
                )
        checksum = hashlib.sha256(data).hexdigest()
        bucket = (
            self.settings.minio_image_bucket
            if entry["media_type"] == "image"
            else self.settings.minio_audio_bucket
            if entry["media_type"] == "audio"
            else self.settings.minio_video_bucket
        )
        # Different bytes from an expired worker must never overwrite the active result.
        key = f"generations/{task_id}/{record_id}/{entry['asset_id']}-{checksum}.{meta['ext']}"
        return {
            **meta,
            "byte_size": len(data),
            "checksum": checksum,
            "locator": ObjectLocation(bucket, key).locator,
        }

    def _describe_canvas_file(self, task, record, entry, path, checksum):
        size = path.stat().st_size
        kind = entry["media_type"]
        if kind == "audio":
            from short_drama.service.media.processing.audio import inspect_audio

            if (record.request_data.get("canvas_parameters") or {}).get("format") == "pcm":
                if not size or size > MAX_MEDIA_BYTES["audio"]:
                    raise ValueError("Media exceeds size limit or is empty")
                meta = {"mime": "audio/pcm", "ext": "pcm"}
            else:
                meta = inspect_audio(path, self.settings, canvas_formats=True)
        else:
            with path.open("rb") as stream:
                meta = inspect_media_stream(stream, size, kind)
                if kind == "video":
                    from short_drama.service.canvas.resources.resource_io import probe_resource_file

                    meta.update(probe_resource_file(path, "video", self.settings))
        bucket = {
            "image": self.settings.minio_image_bucket,
            "video": self.settings.minio_video_bucket,
            "audio": self.settings.minio_audio_bucket,
        }[kind]
        key = f"generations/{task.id}/{record.id}/{entry['asset_id']}-{checksum}.{meta['ext']}"
        return {
            **meta,
            "byte_size": size,
            "checksum": checksum,
            "locator": ObjectLocation(bucket, key).locator,
        }

    def _store(self, task_id, record_id, entry, data):
        meta = self._describe(task_id, record_id, entry, data)
        location = ObjectLocation.parse(
            meta["locator"],
            {
                self.settings.minio_image_bucket,
                self.settings.minio_video_bucket,
                self.settings.minio_audio_bucket,
            },
        )
        bucket, key, checksum = location.bucket, location.object_name, meta["checksum"]
        try:
            existing = self.storage.stat(bucket, key)
        except NotFound:
            existing = None
        if existing is None:
            self.storage.put(bucket, key, BytesIO(data), len(data), meta["mime"])
        else:
            # Never overwrite an already archived object, including from a stale worker.
            with self.storage.open(bucket, key) as stream:
                digest = hashlib.sha256()
                for chunk in stream.stream(64 * 1024):
                    digest.update(chunk)
            if existing.size != len(data) or digest.hexdigest() != checksum:
                raise ValueError("Existing archive object does not match output")
        return meta

    def _link_asset_candidate(
        self, session, request: dict, media_id: int, created_by: int | None
    ) -> str | None:
        source = request.get("source") or {}
        if request.get("image_group_id") or source.get("scene") == "image_operation":
            return None
        if source.get("scene") != "asset_image":
            return None
        asset = session.get(Asset, int(source["asset_id"]), with_for_update=True)
        if asset is None:
            return "source_missing"
        candidates = AssetImageCandidateDAO(session)
        candidate = candidates.get_for_asset(
            asset.id, media_id, for_update=True, created_by=created_by
        )
        if candidate is None:
            candidates.create(
                {"asset_id": asset.id, "media_id": media_id, "created_by": created_by}
            )
        return "linked"

    def save_one(self, task, record, entry, version, token, *, ownership_check=owned_task):
        if entry.get("ignored"):
            return False
        with self.factory.begin() as session:
            lock_resource_project(session, AsyncTask, task.id)
            ownership_check(session, task.id, version, token)
            current_record = session.get(AIGenerationRecord, record.id)
            existing = session.scalar(
                select(MediaAsset).where(
                    MediaAsset.record_id == record.id,
                    MediaAsset.output_index == entry["output_index"],
                )
            )
            if existing is not None:
                if existing.id != int(entry["asset_id"]):
                    raise ValueError("Output identity conflict")
                candidate_status = self._link_asset_candidate(
                    session, current_record.request_data, existing.media_id, task.initiated_by
                )
                self._attach_image_result(
                    session, task, current_record, existing.media_id, entry["output_index"]
                )
                data = dict(current_record.response_data or {})
                manifest = [dict(item) for item in data.get("media_manifest", [])]
                for item in manifest:
                    if item["output_index"] == entry["output_index"]:
                        item["saved"] = True
                        if (
                            current_record.request_data.get("image_group_id")
                            or (current_record.request_data.get("source") or {}).get("scene")
                            == "image_operation"
                        ):
                            item["image_group_saved"] = True
                        if candidate_status is not None:
                            item["candidate_status"] = candidate_status
                data["media_manifest"] = manifest
                current_record.response_data = data
                current_record.updated_at = utcnow()
                return True
        if entry.get("inline_cipher"):
            data = base64.b64decode(self._cipher().decrypt(entry["inline_cipher"]), validate=True)
            entry = {
                **entry,
                **self._store(task.id, record.id, entry, self._processed(record, data)),
            }
        elif not entry.get("locator"):
            if not entry.get("source_cipher"):
                return False
            url = self._cipher().decrypt(entry["source_cipher"])
            options = {}
            if "canvas_auth_version" in record.config_snapshot:
                plaintext = self._cipher().decrypt(record.credential_cipher)
                options = {
                    "snapshot": record.config_snapshot,
                    "credential": decode_canvas_credentials(
                        record.config_snapshot, record.request_data, plaintext
                    ),
                }
            transfer = None
            with ExitStack() as stack:
                try:
                    limit = (
                        max(MAX_MEDIA_BYTES.values())
                        if record.adapter in RUNNINGHUB_ADAPTERS
                        else MAX_MEDIA_BYTES[entry["media_type"]]
                    )
                    if (record.request_data.get("source") or {}).get("scene") == "canvas_node":
                        from short_drama.service.generations.results.transfer import (
                            CanvasTransfer,
                            transfer_temp_root,
                        )

                        transfer = CanvasTransfer(
                            self, task, record, entry, version, token, ownership_check
                        )
                        root = transfer_temp_root()
                        root.mkdir(parents=True, exist_ok=True)
                        directory = stack.enter_context(
                            TemporaryDirectory(
                                prefix=f"{task.id}-{record.id}-{entry['asset_id']}-", dir=root
                            )
                        )
                        path = Path(directory) / "media"
                        mime, checksum = transfer.download(
                            url,
                            limit,
                            options,
                            path,
                            allow_empty=record.adapter in RUNNINGHUB_ADAPTERS,
                        )
                        empty = path.stat().st_size == 0
                    else:
                        data, mime = self.gateway.download_media(url, limit, **options)
                        empty = not data
                except GenerationError as error:
                    from short_drama.service.canvas.generation.video.video_admission import (
                        VIDEO_ADAPTERS,
                    )
                    from short_drama.service.canvas.generation.video.video_policy import (
                        CanvasVideoDownloadError,
                    )

                    if (
                        record.adapter in VIDEO_ADAPTERS
                        or record.adapter == RUNNINGHUB_VIDEO
                        or transfer is not None
                        and task.service_type == "video"
                    ):
                        raise CanvasVideoDownloadError(error) from None
                    raise
                if record.adapter in RUNNINGHUB_ADAPTERS:
                    kind = runninghub_output_kind(url, mime)
                    if empty or kind is None:
                        with self.factory.begin() as session:
                            ownership_check(session, task.id, version, token)
                            current_record = session.get(AIGenerationRecord, record.id)
                            response = dict(current_record.response_data or {})
                            manifest = [dict(item) for item in response.get("media_manifest", [])]
                            for item in manifest:
                                if item["output_index"] == entry["output_index"]:
                                    item.update(
                                        ignored=True,
                                        ignore_reason="empty" if empty else "unsupported_type",
                                    )
                                    item.pop("source_cipher", None)
                                    item.pop("save_error", None)
                            response["media_manifest"] = manifest
                            current_record.response_data = response
                            current_record.updated_at = utcnow()
                        return False
                    entry = {**entry, "media_type": kind}
                if transfer is None:
                    meta = self._store(task.id, record.id, entry, self._processed(record, data))
                else:
                    meta = self._describe_canvas_file(task, record, entry, path, checksum)
                    transfer.finalize(meta)
                entry = {**entry, **meta}
                if transfer is not None:
                    entry["transfer"] = transfer.state
        location = ObjectLocation.parse(
            entry["locator"],
            {
                self.settings.minio_image_bucket,
                self.settings.minio_video_bucket,
                self.settings.minio_audio_bucket,
            },
        )
        stored = self.storage.stat(location.bucket, location.object_name)
        if stored.size != entry["byte_size"]:
            raise ValueError("Stored media size changed")
        with self.factory.begin() as session:
            # 新媒体的项目外键也会加锁；先锁项目，再锁任务，与任务读取事务一致。
            lock_resource_project(session, AsyncTask, task.id)
            ownership_check(session, task.id, version, token)
            current_record = session.get(AIGenerationRecord, record.id)
            asset = session.scalar(
                select(MediaAsset).where(
                    MediaAsset.record_id == record.id,
                    MediaAsset.output_index == entry["output_index"],
                )
            )
            if asset is not None and asset.id != int(entry["asset_id"]):
                raise ValueError("Output identity conflict")
            media = session.scalar(
                select(MediaFile).where(MediaFile.storage_locator == entry["locator"])
            )
            now = utcnow()
            if media is None:
                media = MediaFile(
                    scope_user_id=task.scope_user_id,
                    project_id=task.project_id,
                    created_by=task.initiated_by,
                    updated_by=task.initiated_by,
                    id=next_id(),
                    format_code=entry["mime"],
                    storage_locator=entry["locator"],
                    original_name="",
                    byte_size=entry["byte_size"],
                    width=entry.get("width"),
                    height=entry.get("height"),
                    duration_ms=entry.get("duration_ms"),
                    checksum_sha256=entry["checksum"],
                    **(
                        {"video_metadata": entry["video_metadata"]}
                        if entry.get("video_metadata")
                        else {}
                    ),
                    created_at=now,
                    updated_at=now,
                )
                session.add(media)
                session.flush()
            elif media.checksum_sha256 != entry["checksum"]:
                raise ValueError("Stored metadata does not match output")
            if asset is None:
                label = {"image": "图片", "video": "视频", "audio": "配音"}[entry["media_type"]]
                asset = MediaAsset(
                    id=int(entry["asset_id"]),
                    record_id=record.id,
                    output_index=entry["output_index"],
                    media_id=media.id,
                    media_type=entry["media_type"],
                    name=f"{label}-{task.id}-{entry['output_index']}",
                    row_version=1,
                    created_at=now,
                    updated_at=now,
                )
                session.add(asset)
                session.flush()
            elif asset.media_id != media.id:
                raise ValueError("Output media identity conflict")
            candidate_status = self._link_asset_candidate(
                session, current_record.request_data, media.id, task.initiated_by
            )
            self._attach_image_result(
                session, task, current_record, media.id, entry["output_index"]
            )
            data = dict(current_record.response_data or {})
            manifest = [dict(item) for item in data.get("media_manifest", [])]
            for item in manifest:
                if item["output_index"] == entry["output_index"]:
                    item.update(entry)
                    item.pop("source_cipher", None)
                    item.pop("inline_cipher", None)
                    item.pop("save_error", None)
                    item["saved"] = True
                    if item.get("transfer"):
                        item["transfer"]["phase"] = "complete"
                    if (
                        current_record.request_data.get("image_group_id")
                        or (current_record.request_data.get("source") or {}).get("scene")
                        == "image_operation"
                    ):
                        item["image_group_saved"] = True
                    if candidate_status is not None:
                        item["candidate_status"] = candidate_status
            data["media_manifest"] = manifest
            if task.service_type == "audio":
                data["usage"] = {
                    **data.get("usage", {}),
                    "audio_duration_ms": entry.get("duration_ms"),
                }
            current_record.response_data = data
            current_record.updated_at = now
        return True
