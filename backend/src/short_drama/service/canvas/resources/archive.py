"""Fenced canvas output uploads with stable identities and resumable chunks."""

import hashlib
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from short_drama.domain import CanvasResourceUpload
from short_drama.schemas.canvas.resources.resource import CanvasResourceRead, CanvasResourceStart
from short_drama.service.base import utcnow
from short_drama.service.canvas.resources.resource import CHUNK_SIZE, CanvasResourceService
from short_drama.service.creation.assembly.rendering.renderer import RenderCancelled
from short_drama.service.identity.authentication.actor import business_actor_locked


class CanvasArchiveService(CanvasResourceService):
    def __init__(self, session, settings, storage, job, token):
        super().__init__(session, settings, storage)
        self.job_id, self.project_id, self.canvas_id = job.id, job.project_id, job.canvas_id
        self.token = token
        # Trusted Worker identity only; HTTP/session identities cannot construct archives.
        with session.begin():
            session.info["actor"] = business_actor_locked(
                session, user_id=job.user_id, request_id=self.request_id
            )
        session.info["request_project"] = job.project_id

    @property
    def _identity_hash(self):
        return hashlib.sha256(self.archive_key(self.job_id).encode()).hexdigest()

    def _scope(self, canvas_key):
        scope = super()._scope(canvas_key)
        self._lease()
        if scope != self._expected_scope():
            raise RenderCancelled()
        return scope

    def _upload(self, identifier: int, *, mode: str | None = None) -> CanvasResourceUpload:
        # 父项目/画布/任务先于上传锁，与API取消及权限变更保持同一顺序。
        self._lease()
        upload = super()._upload(identifier, mode=mode)
        self._identity(upload)
        return upload

    def _identity(self, upload: CanvasResourceUpload) -> None:
        if (
            upload.user_id != self.actor_id
            or upload.project_id != self.project_id
            or upload.canvas_id != self.canvas_id
            or upload.idempotency_hash != self._identity_hash
            or upload.mode != "chunked"
            or upload.declared_json.get("kind") != "video"
            or upload.declared_json.get("file_name") != self.file_name
        ):
            raise RuntimeError(self.identity_error)

    def recover(self) -> CanvasResourceRead | None:
        """先恢复已归档或已完整提交的分片；不因丢失回执再次编码。"""
        with self._transaction():
            self._lease()
            upload = self.resources.by_key(self.actor_id, self._identity_hash)
            if upload is None:
                return None
            self._identity(upload)
            count = (upload.byte_size + CHUNK_SIZE - 1) // CHUNK_SIZE
            chunks = self.resources.chunks(upload.id)
            complete = len(chunks) == count and all(
                part.chunk_index == index for index, part in enumerate(chunks)
            )
            identifier = upload.id
            ready = upload.status == "ready"
            if not ready:
                upload.expires_at = utcnow() + timedelta(minutes=90)
        return self.complete(identifier) if ready or complete else None

    def store(
        self,
        rendered,
        canvas_key: str | None,
        progress: Callable[..., None],
    ) -> CanvasResourceRead:
        width, height = self.output_size or (rendered.width, rendered.height)
        request = CanvasResourceStart(
            file_name=self.file_name,
            kind="video",
            size=rendered.size,
            width=width,
            height=height,
            duration_ms=rendered.duration_ms,
        )
        progress(self.progress_text, 92, True)
        upload = self.start(request, self.archive_key(self.job_id), canvas_key)
        with rendered.path.open("rb") as stream:
            for index in range(upload["chunk_count"]):
                progress(self.progress_text, 94, True)
                self.put_chunk(upload["upload_id"], index, stream.read(CHUNK_SIZE))
        progress(self.progress_text, 96, True)
        return self.complete(upload["upload_id"])

    def snapshot(self, resource_id: str) -> dict[str, Any]:
        with self._transaction(read_only=True):
            self._lease()
            upload = self.resources.by_key(self.actor_id, self._identity_hash)
            if upload is None or upload.status != "ready" or upload.media_id != int(resource_id):
                raise RuntimeError(self.receipt_error)
            self._identity(upload)
            media = self.resources.resource(upload.media_id, lock=True)
            self._validate_media(media)
            if media.storage_locator != upload.storage_locator:
                raise RuntimeError(self.media_error)
            return {
                "media_id": str(media.id),
                "locator": media.storage_locator,
                "checksum": media.checksum_sha256,
                "size": media.byte_size,
                "width": media.width,
                "height": media.height,
                "duration_ms": media.duration_ms,
            }
