"""Manual video upload stores first, then registers history in a short Project transaction."""

from short_drama.dao.base import BaseDAO
from short_drama.domain import MediaAsset
from short_drama.service.base import utcnow
from short_drama.service.creation.storyboard.videos.native_media import inspect_video_upload
from short_drama.service.creation.storyboard.videos.video import ShotVideoService
from short_drama.service.media.files.files import MediaFileService
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.files.upload_cleanup import cleanup_unreferenced_uploads


class ShotVideoUploadService(ShotVideoService):
    def upload(self, project_id, workspace_id, episode_id, shot_id, file):
        with self._transaction():
            self.scoped_target(project_id, workspace_id, episode_id, shot_id, writable=True)
        storage, stored = StorageService(self.storage, self.settings), []
        try:
            with inspect_video_upload(file.file, self.settings) as video:
                stored.append(
                    storage.upload(
                        video.stream, length=video.byte_size, content_type=video.content_type
                    )
                )
                with self._transaction():
                    _project, shot = self.scoped_target(
                        project_id, workspace_id, episode_id, shot_id, writable=True
                    )
                    name = (file.filename or "上传视频")[:255]
                    media = MediaFileService(self.session).record_upload_locked(
                        stored[0],
                        name=name,
                        checksum=video.checksum_sha256,
                        metadata=video.metadata,
                        scope=(None, shot.project_id),
                    )
                    BaseDAO(self.session, MediaAsset).create(
                        {
                            "record_id": None,
                            "output_index": 1,
                            "media_id": media.id,
                            "media_type": "video",
                            "name": name.strip() or "上传视频",
                            "row_version": 1,
                            "created_at": utcnow(),
                            "updated_at": utcnow(),
                        }
                    )
                    result = self.read_result(self.record_result_locked(shot, media.id))
            return result
        except Exception:
            cleanup_unreferenced_uploads(self.session, storage, stored)
            raise
