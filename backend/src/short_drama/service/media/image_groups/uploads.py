"""Manual image batches: inspect/store outside locks, then atomically register history."""

from short_drama.core.exceptions import WorkflowError
from short_drama.dao.base import BaseDAO
from short_drama.domain import MediaAsset
from short_drama.schemas.media.image_groups.groups import ImageGroupRead
from short_drama.service.base import utcnow
from short_drama.service.creation.assets.images.image import inspect_image_upload
from short_drama.service.media.files.files import MediaFileService
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.files.upload_cleanup import cleanup_unreferenced_uploads
from short_drama.service.media.image_groups.groups import ImageGroupService


class ImageUploadService(ImageGroupService):
    def upload_asset(self, project_id, workspace_id, asset_id, files):
        return self._upload("asset", project_id, workspace_id, asset_id, files)

    def upload_shot(self, project_id, workspace_id, episode_id, shot_id, files):
        return self._upload("shot", project_id, workspace_id, shot_id, files, episode_id=episode_id)

    def _upload(self, kind, project_id, workspace_id, identifier, files, *, episode_id=None):
        if not 1 <= len(files) <= 25:
            raise WorkflowError("invalid_image_count", "每组须上传 1–25 张图片", 422)
        with self._transaction():
            self.scoped_target(
                kind, project_id, workspace_id, identifier, episode_id=episode_id, writable=True
            )
        inspected, stored = [], []
        storage = StorageService(self.storage, self.settings)
        try:
            for upload in files:
                inspected.append(inspect_image_upload(upload.file, upload.content_type))
            for image in inspected:
                stored.append(
                    storage.upload(
                        image.stream, length=image.byte_size, content_type=image.content_type
                    )
                )
            with self._transaction():
                row, scope = self.scoped_target(
                    kind, project_id, workspace_id, identifier, episode_id=episode_id, writable=True
                )
                group = self.new_group(
                    kind,
                    row,
                    scope,
                    len(files),
                    "upload",
                    activate=False,
                    source_context={
                        "project_id": str(row.project_id),
                        "workspace_id": str(row.workspace_id),
                        "target_kind": kind,
                        "target_id": str(row.id),
                        "target_version": str(row.row_version),
                        **({"episode_id": str(row.episode_id)} if kind == "shot" else {}),
                    },
                )
                self._register(group, scope, files, inspected, stored)
                group.status = "completed"
                self.session.flush()
                result = ImageGroupRead.model_validate(self.read_group(group))
            return result
        except Exception:
            cleanup_unreferenced_uploads(self.session, storage, stored)
            raise
        finally:
            for image in inspected:
                image.stream.close()

    def _register(self, group, scope, files, inspected, stored):
        items = self.groups.items(group.id, lock=True)
        for item, upload, image, stored_image in zip(items, files, inspected, stored, strict=True):
            name = (upload.filename or "上传图片")[:255]
            media = MediaFileService(self.session).record_upload_locked(
                stored_image,
                name=name,
                checksum=image.checksum_sha256,
                metadata={"width": image.width, "height": image.height},
                scope=scope,
            )
            BaseDAO(self.session, MediaAsset).create(
                {
                    "record_id": None,
                    "output_index": item.output_index,
                    "media_id": media.id,
                    "media_type": "image",
                    "name": name.strip() or "上传图片",
                    "row_version": 1,
                    "created_at": utcnow(),
                    "updated_at": utcnow(),
                }
            )
            item.media_id = media.id
        self.session.flush()
