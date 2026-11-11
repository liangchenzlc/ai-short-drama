from short_drama.core.exceptions import NotFound
from short_drama.dao.creation.writing.episodes.revisions import EpisodeRevisionDAO
from short_drama.schemas.creation.writing.episodes.revisions import (
    EpisodeRevisionDetail,
    EpisodeRevisionRead,
)
from short_drama.service.base import utcnow


class EpisodeRevisionService:
    def __init__(self, session):
        self.session = session
        self.dao = EpisodeRevisionDAO(session)

    def append_locked(self, episode, *, before_content, before_version, source):
        """Caller owns the project lock and transaction; episode already holds its new state."""
        return self.dao.create(
            {
                "episode_id": episode.id,
                "before_version": before_version,
                "after_version": episode.row_version,
                "source": source,
                "before_content": before_content,
                "after_content": episode.script,
                "created_at": utcnow(),
                "created_by": getattr(self.session.info.get("actor"), "user_id", None),
            }
        )

    def append_rename_locked(self, episode, *, old_name, new_name):
        """Snapshot in SQL before the caller updates the locked episode's script."""
        return self.dao.create_replacement(
            {
                "episode_id": episode.id,
                "before_version": episode.row_version,
                "after_version": episode.row_version + 1,
                "source": "rename",
                "created_at": utcnow(),
                "created_by": getattr(self.session.info.get("actor"), "user_id", None),
            },
            old_name=old_name,
            new_name=new_name,
        )

    def read_locked(self, episode_id, *, offset=0, limit=20, revision_id=None):
        """Caller has resolved the visible episode in the same read transaction."""
        if revision_id is not None:
            row = self.dao.detail(episode_id, revision_id)
            if row is None:
                raise NotFound("分集正文变更记录不存在")
            return EpisodeRevisionDetail.model_validate(row)
        return {
            "items": [
                EpisodeRevisionRead.model_validate(row)
                for row in self.dao.for_episode(episode_id, offset, limit)
            ]
        }
