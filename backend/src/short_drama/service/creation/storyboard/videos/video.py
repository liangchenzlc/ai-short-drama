"""Video history and its single current slot share the owning Project transaction."""

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.storyboard.management.storyboard import (
    advance_shot_version,
    require_shot_version,
)
from short_drama.dao.creation.storyboard.videos.video import ShotVideoDAO
from short_drama.domain import ShotVideo
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.storyboard.videos.video import (
    CurrentVideoSet,
    ShotVideoPage,
    ShotVideoRead,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.writing.script.publication import publish
from short_drama.service.media.files.storage import StorageService


class ShotVideoService(BaseService):
    model = ShotVideo

    def __init__(self, session, settings=None, storage=None):
        super().__init__(session)
        self.dao = ShotVideoDAO(session)
        self.settings, self.storage = settings, storage
        self.storyboard = ProjectStoryboardService(session, settings, storage)

    def scoped_target(self, project_id, workspace_id, episode_id, shot_id, *, writable=False):
        project, episode = self.storyboard._scope(
            project_id, workspace_id, episode_id, for_update=writable
        )
        shot = self.storyboard._scoped_shot(project, episode, shot_id, for_update=writable)
        if writable:
            self.storyboard._writable(project, episode)
        return project, shot

    def read_result(self, video):
        return self._result(*self.dao.read_row(video.id))

    def _result(self, row, media, record):
        return ShotVideoRead(
            **{
                name: getattr(row, name)
                for name in (
                    "id",
                    "project_id",
                    "shot_id",
                    "media_id",
                    "created_at",
                    "updated_at",
                    "created_by",
                    "updated_by",
                )
            },
            is_current=row.active_slot == 1,
            media=media,
            url=StorageService(self.storage, self.settings).download_url(media.storage_locator)
            if self.storage is not None and self.settings is not None
            else None,
            record_id=record.id if record else None,
            request_duration_ms=(record.request_data.get("parameters") or {}).get("duration_ms")
            if record
            else None,
        )

    def list(self, project_id, workspace_id, episode_id, shot_id, offset=0, limit=20):
        self.dao.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            _project, shot = self.scoped_target(project_id, workspace_id, episode_id, shot_id)
            rows, total = self.dao.history(shot.id, offset, limit)
            return ShotVideoPage(
                items=[self._result(*row) for row in rows],
                total=total,
                offset=offset,
                limit=limit,
            )

    def record_result_locked(self, shot, media_id):
        """Register/reuse history without selecting it; caller already owns Project lock."""
        self.scoped_target(
            shot.project_id, shot.workspace_id, shot.episode_id, shot.id, writable=True
        )
        media = self._validate_media(media_id, "video")
        if media.scope_user_id is not None or media.project_id != shot.project_id:
            raise NotFound("视频文件不属于此项目")
        existing = self.dao.for_shot(shot.id, media_id=media.id)
        if existing is not None:
            return existing
        return self.dao.create(
            self._creation_audit(
                {
                    "project_id": shot.project_id,
                    "shot_id": shot.id,
                    "media_id": media.id,
                    "active_slot": None,
                }
            )
        )

    def select_current(self, project_id, workspace_id, episode_id, shot_id, payload):
        data = CurrentVideoSet.model_validate(payload)
        with self._transaction():
            project, shot = self.scoped_target(
                project_id, workspace_id, episode_id, shot_id, writable=True
            )
            self.select_current_locked(shot, data.video_id, row_version=data.row_version)
            return self.storyboard._shot(project, shot)

    def select_current_locked(self, shot, video_id, *, row_version):
        self.scoped_target(
            shot.project_id, shot.workspace_id, shot.episode_id, shot.id, writable=True
        )
        video = self.dao.for_shot(shot.id, video_id=parse_identifier(video_id))
        if video is None:
            raise NotFound("视频不属于此镜头")
        require_shot_version(shot, parse_identifier(row_version))
        media = self._validate_media(video.media_id, "video")
        if media.scope_user_id is not None or media.project_id != shot.project_id:
            raise NotFound("视频文件不属于此项目")
        quality = (media.video_metadata or {}).get("native_quality")
        if quality is not None and not quality.get("technical_pass"):
            raise WorkflowError("native_audio_invalid", "原生视频没有通过音轨检查，不能采用", 422)
        if video.active_slot == 1:
            return video
        current = self.dao.current(shot.id, lock=True)
        if current is not None:
            self._set_slot(current, None)
            self.session.flush()
        publish(media)
        self._set_slot(video, 1)
        self._advance(shot)
        self.session.flush()
        return video

    def withdraw_current(self, project_id, workspace_id, episode_id, shot_id, *, row_version):
        with self._transaction():
            _project, shot = self.scoped_target(
                project_id, workspace_id, episode_id, shot_id, writable=True
            )
            self.withdraw_current_locked(shot, row_version=row_version)

    def withdraw_current_locked(self, shot, *, row_version):
        self.scoped_target(
            shot.project_id, shot.workspace_id, shot.episode_id, shot.id, writable=True
        )
        require_shot_version(shot, parse_identifier(row_version))
        current = self.dao.current(shot.id, lock=True)
        if current is not None:
            self._set_slot(current, None)
            self._advance(shot)
            self.session.flush()

    def _set_slot(self, video, slot):
        video.active_slot = slot
        video.updated_at = utcnow()
        video.updated_by = getattr(self.session.info.get("actor"), "user_id", None)

    def _advance(self, shot):
        advance_shot_version(shot)
        shot.updated_at = utcnow()
        shot.updated_by = getattr(self.session.info.get("actor"), "user_id", None)
