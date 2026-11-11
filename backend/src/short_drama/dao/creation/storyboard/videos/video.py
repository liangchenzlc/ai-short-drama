from sqlalchemy import func, select

from short_drama.dao.base import BaseDAO
from short_drama.domain import AIGenerationRecord, MediaAsset, MediaFile, ShotVideo


class ShotVideoDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, ShotVideo)

    def current(self, shot_id, *, lock=False):
        query = select(ShotVideo).where(ShotVideo.shot_id == shot_id, ShotVideo.active_slot == 1)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.session.scalar(query)

    def for_shot(self, shot_id, *, video_id=None, media_id=None):
        query = select(ShotVideo).where(ShotVideo.shot_id == shot_id)
        if video_id is not None:
            query = query.where(ShotVideo.id == video_id)
        if media_id is not None:
            query = query.where(ShotVideo.media_id == media_id)
        return self.session.scalar(
            query.with_for_update().execution_options(populate_existing=True)
        )

    def read_row(self, video_id):
        return self.session.execute(self._rows().where(ShotVideo.id == video_id)).one()

    def history(self, shot_id, offset, limit):
        total = self.session.scalar(
            select(func.count()).select_from(ShotVideo).where(ShotVideo.shot_id == shot_id)
        )
        rows = self.session.execute(
            self._rows()
            .where(ShotVideo.shot_id == shot_id)
            .order_by(ShotVideo.created_at.desc(), ShotVideo.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return rows, total

    def _rows(self):
        return (
            select(ShotVideo, MediaFile, AIGenerationRecord)
            .join(MediaFile, MediaFile.id == ShotVideo.media_id)
            .outerjoin(MediaAsset, MediaAsset.media_id == MediaFile.id)
            .outerjoin(AIGenerationRecord, AIGenerationRecord.id == MediaAsset.record_id)
        )
