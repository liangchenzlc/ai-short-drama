"""Task-specific lease and media policy for the shared canvas archive."""

from sqlalchemy import select

from short_drama.domain import CanvasRenderJob, MediaFile, ProjectCanvas
from short_drama.domain.identity.accounts.user import User
from short_drama.service.canvas.resources.archive import CanvasArchiveService
from short_drama.service.creation.assembly.rendering.renderer import RenderCancelled

FILE_NAME = "timeline-render.mp4"


def archive_key(job_id: int) -> str:
    return f"canvas-render:{job_id}:0"


class CanvasRenderArchiveService(CanvasArchiveService):
    archive_key = staticmethod(archive_key)
    file_name = FILE_NAME
    request_id = "canvas-render"
    progress_text = "写入资源…"
    output_size = None
    identity_error = "时间线成片归档身份校验失败"
    receipt_error = "时间线成片归档回执校验失败"
    media_error = "时间线成片媒体归属校验失败"

    def _lease(self) -> ProjectCanvas:
        canvas = self.canvases.require_canvas(self.project_id, self.canvas_id, lock=True)
        job = self.session.scalar(
            select(CanvasRenderJob)
            .where(CanvasRenderJob.id == self.job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        user = self.session.scalar(
            select(User)
            .where(User.id == self.actor_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            job is None
            or job.status != "running"
            or job.lease_token != self.token
            or job.cancel_requested
            or (job.user_id, job.project_id, job.canvas_id)
            != (self.actor_id, self.project_id, self.canvas_id)
            or user is None
            or user.status != "active"
            or not user.email_verified_at
        ):
            raise RenderCancelled()
        return canvas

    def _expected_scope(self):
        return None, self.project_id, self.canvas_id

    def _validate_media(self, media):
        if (
            not isinstance(media, MediaFile)
            or media.created_by != self.actor_id
            or media.project_id != self.project_id
            or media.format_code != "video/mp4"
        ):
            raise RuntimeError(self.media_error)
