"""Synchronous MinIO SDK adapter. One client/pool per application process."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import BinaryIO

import urllib3
from minio import Minio
from minio.error import InvalidResponseError, S3Error, ServerError
from urllib3.response import BaseHTTPResponse

from short_drama.core.config import Settings
from short_drama.core.exceptions import ConfigurationError, NotFound, StorageUnavailable
from short_drama.storage.models import ObjectLocation, StoredObject


class MinioStorage:
    def __init__(self, settings: Settings, client: Minio | None = None):
        self.settings = settings
        self._pool = None
        self._client = client
        self._provider_client = None
        self._provider_pool = None
        if client is None and all(
            (settings.minio_endpoint, settings.minio_access_key, settings.minio_secret_key)
        ):
            self._pool = urllib3.PoolManager(
                num_pools=2,
                maxsize=10,
                timeout=urllib3.Timeout(
                    connect=settings.minio_connect_timeout, read=settings.minio_read_timeout
                ),
                retries=urllib3.Retry(
                    total=2,
                    connect=2,
                    read=0,
                    status=0,
                    allowed_methods=frozenset({"GET", "HEAD"}),
                    backoff_factor=0.2,
                ),
                cert_reqs="CERT_REQUIRED",
            )
            self._client = Minio(
                settings.minio_endpoint,
                access_key=settings.minio_access_key.get_secret_value(),
                secret_key=settings.minio_secret_key.get_secret_value(),
                secure=settings.minio_secure,
                region=settings.minio_region,
                http_client=self._pool,
            )

    @property
    def client(self) -> Minio:
        if self._client is None:
            raise ConfigurationError("Object storage is not configured")
        return self._client

    @contextmanager
    def _errors(self):
        try:
            yield
        except S3Error as error:
            if error.code in {"NoSuchKey", "NoSuchObject", "NoSuchVersion"}:
                raise NotFound("Storage object does not exist") from None
            raise StorageUnavailable("Object storage is unavailable") from None
        except (urllib3.exceptions.HTTPError, InvalidResponseError, ServerError, OSError):
            raise StorageUnavailable("Object storage is unavailable") from None

    def check_buckets(self) -> dict[str, str]:
        buckets = [self.settings.minio_image_bucket, self.settings.minio_video_bucket]
        if self.settings.audio_production_enabled:
            buckets.append(self.settings.minio_audio_bucket)
        with self._errors():
            for bucket in buckets:
                if not self.client.bucket_exists(bucket):
                    raise StorageUnavailable("Required storage bucket is unavailable")
        return {
            "image": "ok",
            "video": "ok",
            **({"audio": "ok"} if self.settings.audio_production_enabled else {}),
        }

    def put(
        self,
        bucket: str,
        key: str,
        data: BinaryIO,
        length: int,
        content_type: str,
        *,
        single_part: bool = False,
    ) -> StoredObject:
        with self._errors():
            result = self.client.put_object(
                bucket,
                key,
                data,
                length=length,
                content_type=content_type,
                **({"part_size": max(length, 5 * 1024**2)} if single_part else {}),
            )
        return StoredObject(
            bucket=bucket,
            object_name=key,
            storage_locator=ObjectLocation(bucket, key).locator,
            size=length,
            content_type=content_type,
            etag=result.etag,
            version_id=result.version_id,
        )

    def stat(self, bucket: str, key: str) -> StoredObject:
        with self._errors():
            result = self.client.stat_object(bucket, key)
        return StoredObject(
            bucket=bucket,
            object_name=key,
            storage_locator=ObjectLocation(bucket, key).locator,
            size=result.size,
            content_type=result.content_type or "application/octet-stream",
            etag=result.etag,
            version_id=result.version_id,
            last_modified=result.last_modified,
        )

    @contextmanager
    def open(
        self, bucket: str, key: str, *, offset: int = 0, length: int = 0
    ) -> Iterator[BaseHTTPResponse]:
        with self._errors():
            response = (
                self.client.get_object(bucket, key, offset=offset, length=length)
                if offset or length
                else self.client.get_object(bucket, key)
            )
        try:
            with self._errors():
                yield response
        finally:
            try:
                response.close()
            finally:
                response.release_conn()

    def remove(self, bucket: str, key: str, version_id: str | None = None) -> None:
        with self._errors():
            self.client.remove_object(bucket, key, version_id=version_id)

    def iter_objects(
        self, bucket: str, prefix: str, *, include_versions: bool = False
    ) -> Iterator[StoredObject]:
        with self._errors():
            for item in self.client.list_objects(
                bucket, prefix=prefix, recursive=True, include_version=include_versions
            ):
                if item.is_dir:
                    continue
                yield StoredObject(
                    bucket=bucket,
                    object_name=item.object_name,
                    storage_locator=ObjectLocation(bucket, item.object_name).locator,
                    size=item.size or 0,
                    content_type="application/octet-stream",
                    etag=item.etag,
                    version_id=item.version_id,
                    last_modified=item.last_modified,
                )

    def presigned_get(
        self, bucket: str, key: str, expires_seconds: int, *, response_headers=None
    ) -> str:
        with self._errors():
            return self.client.presigned_get_object(
                bucket,
                key,
                expires=timedelta(seconds=expires_seconds),
                response_headers=response_headers,
            )

    def provider_presigned_get(self, bucket: str, key: str) -> str:
        """签名供应商引用；显式 region 和静态凭据使签名不查询公网地域。"""
        if not self.settings.provider_references_enabled or not all(
            (
                self.settings.minio_region.strip(),
                self.settings.minio_access_key,
                self.settings.minio_secret_key,
            )
        ):
            raise ConfigurationError("Provider reference storage is not configured")
        if self._provider_client is None:
            self._provider_pool = urllib3.PoolManager(cert_reqs="CERT_REQUIRED")
            try:
                self._provider_client = Minio(
                    self.settings.minio_public_endpoint,
                    access_key=self.settings.minio_access_key.get_secret_value(),
                    secret_key=self.settings.minio_secret_key.get_secret_value(),
                    secure=True,
                    region=self.settings.minio_region,
                    http_client=self._provider_pool,
                )
            except (TypeError, ValueError):
                self._provider_pool.clear()
                self._provider_pool = None
                raise ConfigurationError(
                    "Provider reference storage configuration is invalid"
                ) from None
        try:
            with self._errors():
                return self._provider_client.presigned_get_object(
                    bucket,
                    key,
                    expires=timedelta(seconds=self.settings.minio_provider_presign_expiry),
                )
        except (TypeError, ValueError):
            raise ConfigurationError("Provider reference storage signing failed") from None

    def close(self) -> None:
        if self._pool is not None:
            self._pool.clear()
        if self._provider_pool is not None:
            self._provider_pool.clear()

    def copy(
        self, bucket: str, source_name: str, target_name: str, *, source_bucket: str | None = None
    ) -> StoredObject:
        from minio.commonconfig import CopySource

        with self._errors():
            self.client.copy_object(
                bucket, target_name, CopySource(source_bucket or bucket, source_name)
            )
            return self.stat(bucket, target_name)

    def compose(
        self, bucket: str, sources: list[str], target: str, content_type: str
    ) -> StoredObject:
        from minio.commonconfig import ComposeSource

        with self._errors():
            self.client.compose_object(
                bucket,
                target,
                [ComposeSource(bucket, source) for source in sources],
                metadata={"Content-Type": content_type},
            )
            return self.stat(bucket, target)

    def iter_incomplete_uploads(self, bucket: str, prefix: str):
        """MinIO 7.2 exposes these S3 calls only through its private client API."""
        marker = upload_marker = None
        while True:
            with self._errors():
                result = self.client._list_multipart_uploads(
                    bucket, key_marker=marker, upload_id_marker=upload_marker
                )
                for upload in result.uploads:
                    if not upload.object_name.startswith(prefix) or not upload.upload_id:
                        continue
                    try:
                        # Some MinIO releases list uploads from other buckets and
                        # omit uploads when a prefix is specified. Verify ownership.
                        self.client._list_parts(
                            bucket, upload.object_name, upload.upload_id, max_parts=1
                        )
                    except S3Error as error:
                        if error.code == "NoSuchUpload":
                            continue
                        raise
                    yield upload
            if not result.is_truncated or not result.uploads:
                break
            last = result.uploads[-1]
            marker, upload_marker = last.object_name, last.upload_id

    def abort_incomplete_upload(self, bucket: str, key: str, upload_id: str) -> None:
        with self._errors():
            self.client._abort_multipart_upload(bucket, key, upload_id)

    def bucket_exists(self, bucket: str) -> bool:
        with self._errors():
            return self.client.bucket_exists(bucket)
