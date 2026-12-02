import hashlib
import io
import re
from datetime import UTC, datetime
from typing import BinaryIO
from urllib.parse import quote

from short_drama.core.config import Settings
from short_drama.core.exceptions import BusinessError, NotFound
from short_drama.storage.minio import MinioStorage
from short_drama.storage.models import ObjectLocation, StoredObject
from short_drama.utils.snowflake import next_id

_MIME = re.compile(r"^(image|video|audio)/[a-z0-9][a-z0-9!#$&^_.+-]*$")
_DOCUMENT_EXTENSIONS = {"text/plain": ".txt", "text/markdown": ".md"}
_EXTENSIONS = {
    **_DOCUMENT_EXTENSIONS,
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/mp4": ".m4a",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
    "image/svg+xml": ".svg",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/mpeg": ".mpeg",
    "video/x-msvideo": ".avi",
    "video/x-matroska": ".mkv",
}


class StorageService:
    """Storage primitives; callers own media metadata and reference-aware deletion."""

    def __init__(self, storage: MinioStorage, settings: Settings):
        self.storage = storage
        self.settings = settings
        self._buckets = {
            "image": settings.minio_image_bucket,
            "video": settings.minio_video_bucket,
            "audio": settings.minio_audio_bucket,
        }

    def _location(self, locator: str) -> ObjectLocation:
        return ObjectLocation.parse(locator, allowed_buckets=set(self._buckets.values()))

    def check_storage(self) -> dict[str, str]:
        return self.storage.check_buckets()

    def upload(self, data: BinaryIO, *, length: int, content_type: str) -> StoredObject:
        if type(length) is not int or not 0 <= length <= 5 * 1024**4:
            raise BusinessError("Upload length must be a nonnegative integer of at most 5 TiB")
        if (
            not isinstance(content_type, str)
            or len(content_type) > 127
            or not (_MIME.fullmatch(content_type) or content_type in _DOCUMENT_EXTENSIONS)
        ):
            raise BusinessError("Unsupported media MIME type")
        if not callable(getattr(data, "read", None)):
            raise BusinessError("Upload requires a binary stream")
        location = self.upload_location(content_type)
        return self.storage.put(location.bucket, location.object_name, data, length, content_type)

    def upload_location(self, content_type: str) -> ObjectLocation:
        kind = content_type.split("/", 1)[0]
        bucket = self._buckets["image" if kind == "text" else kind]
        key = f"{datetime.now(UTC):%Y/%m/%d}/{next_id()}{_EXTENSIONS.get(content_type, '')}"
        return ObjectLocation(bucket, key)

    def copy_for_upload(self, locator: str, content_type: str) -> StoredObject:
        source = self._location(locator)
        target = self.upload_location(content_type)
        return self.storage.copy(
            target.bucket, source.object_name, target.object_name, source_bucket=source.bucket
        )

    def stat(self, locator: str) -> StoredObject:
        location = self._location(locator)
        return self.storage.stat(location.bucket, location.object_name)

    def agent_resource_location(self, data: bytes, *, invocation_id: str, content_type: str):
        if (
            not re.fullmatch(r"(?:turn|operation):[1-9][0-9]*", invocation_id)
            or not 0 < len(data) <= 4 * 1024**2
        ):
            raise BusinessError("Invalid Agent resource publication")
        kind = content_type.split("/", 1)[0]
        general_file = invocation_id.startswith("operation:")
        if general_file:
            if not re.fullmatch(r"[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*", content_type):
                raise BusinessError("Invalid Agent file MIME type")
        elif content_type not in {"image/jpeg", "image/png", "audio/mpeg"}:
            raise BusinessError("Unsupported Agent derived resource")
        key = (
            f"agent-harness/{invocation_id.replace(':', '/')}/"
            f"{hashlib.sha256(data).hexdigest()}{_EXTENSIONS.get(content_type, '')}"
        )
        bucket = self._buckets["image" if general_file else kind]
        return ObjectLocation(bucket, key)

    def freeze_agent_resource(self, data: bytes, *, invocation_id: str, content_type: str):
        """A retry reuses the immutable object; the caller retains its authorized reference."""
        target = self.agent_resource_location(
            data, invocation_id=invocation_id, content_type=content_type
        )
        try:
            return self.storage.stat(target.bucket, target.object_name)
        except NotFound:
            return self.storage.put(
                target.bucket, target.object_name, io.BytesIO(data), len(data), content_type
            )

    def open(self, locator: str):
        """Use as a context manager; stream with response.stream(chunk_size)."""
        location = self._location(locator)
        return self.storage.open(location.bucket, location.object_name)

    def delete(self, locator: str, *, version_id: str | None = None) -> None:
        """Physical deletion primitive; business callers must first check references.

        With versioning enabled, omit version_id for a delete marker or pass the
        returned upload version ID to remove that exact version.
        """
        location = self._location(locator)
        self.storage.remove(location.bucket, location.object_name, version_id=version_id)

    def download_url(
        self, locator: str, *, expires_seconds: int | None = None, filename: str | None = None
    ) -> str:
        location = self._location(locator)
        expiry = self.settings.minio_presign_expiry if expires_seconds is None else expires_seconds
        if type(expiry) is not int or not 1 <= expiry <= 604800:
            raise BusinessError("Signed URL expiry must be an integer between 1 and 604800 seconds")
        if getattr(self.settings, "auth_enabled", True):
            expiry = min(expiry, 300)
        if filename is not None:
            disposition = f"attachment; filename*=UTF-8''{quote(filename, safe='')}"
            return self.storage.presigned_get(
                location.bucket,
                location.object_name,
                expiry,
                response_headers={"response-content-disposition": disposition},
            )
        return self.storage.presigned_get(location.bucket, location.object_name, expiry)
