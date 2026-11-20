"""Upload durable input images before an independent generation task exists."""

from sqlalchemy import func, select

from short_drama.core.exceptions import WorkflowError
from short_drama.core.identity import require_actor
from short_drama.domain.media.files.files import MediaFile
from short_drama.service.base import BaseService, utcnow
from short_drama.service.media.files.image_upload import MAX_UPLOAD_BYTES, inspect_image_upload
from short_drama.service.media.files.storage import StorageService


class TaskReferenceService(BaseService):
    model = MediaFile

    def __init__(self, session, settings, storage):
        super().__init__(session)
        self.storage = (
            storage
            if callable(getattr(storage, "upload", None))
            else StorageService(storage, settings)
        )
        self.media = self.dao

    def upload(self, stream, length, name, content_type=None):
        result, _ = self._upload_image(stream, length, name, content_type)
        return result

    def _persist_upload(self, inspected, stored, original_name):
        with self._transaction():
            now = utcnow()
            media = self.media.create(
                {
                    "scope_user_id": require_actor(self.session).user_id,
                    "project_id": None,
                    "format_code": inspected.content_type,
                    "storage_locator": stored.storage_locator,
                    "original_name": (original_name or "参考图片")[:255],
                    "byte_size": inspected.byte_size,
                    "width": inspected.width,
                    "height": inspected.height,
                    "duration_ms": None,
                    "checksum_sha256": inspected.checksum_sha256,
                    "created_at": now,
                    "updated_at": now,
                }
            )
            return {
                "media_id": str(media.id),
                "name": media.original_name,
                "url": self.storage.download_url(media.storage_locator),
                "width": media.width,
                "height": media.height,
            }, True

    def _storage_locator_exists(self, locator):
        """Resolve uncertain commit outcomes before compensating an uploaded object."""
        with self._transaction():
            return (
                self.session.scalar(
                    select(func.count())
                    .select_from(MediaFile)
                    .where(MediaFile.storage_locator == locator)
                )
                > 0
            )

    def _upload_image(self, stream, length, name, content_type=None):
        if length is not None and (
            type(length) is not int or length < 0 or length > MAX_UPLOAD_BYTES
        ):
            raise WorkflowError("upload_too_large", "Image upload must not exceed 20 MiB", 413)
        inspected = inspect_image_upload(stream, content_type)
        if length is not None and length != inspected.byte_size:
            inspected.stream.close()
            raise WorkflowError("invalid_image", "Upload byte length does not match the file", 422)
        stored = None
        try:
            stored = self.storage.upload(
                inspected.stream,
                length=inspected.byte_size,
                content_type=inspected.content_type,
            )
            try:
                result, created = self._persist_upload(inspected, stored, name)
            except Exception:
                # A failed commit acknowledgement is ambiguous. Delete only after a fresh
                # database check proves the locator never became durable. If that check is
                # unavailable, retain the object for reconciliation.
                try:
                    locator_exists = self._storage_locator_exists(stored.storage_locator)
                except Exception:
                    locator_exists = True
                if not locator_exists:
                    try:
                        self.storage.delete(stored.storage_locator, version_id=stored.version_id)
                    except Exception:
                        pass
                raise
            if not created:
                self.storage.delete(stored.storage_locator, version_id=stored.version_id)
            return result, created
        except Exception:
            raise
        finally:
            inspected.stream.close()
