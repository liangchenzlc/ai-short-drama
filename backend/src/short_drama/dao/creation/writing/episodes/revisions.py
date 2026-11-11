from sqlalchemy import select
from sqlalchemy.orm import load_only

from short_drama.dao.base import BaseDAO
from short_drama.dao.creation.writing.episodes.episode import script_replacement
from short_drama.domain import Episode, EpisodeScriptRevision


class EpisodeRevisionDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, EpisodeScriptRevision)

    def create_replacement(self, values, *, old_name, new_name):
        episode = Episode.id == values["episode_id"]
        return self.create(
            values
            | {
                "before_content": select(Episode.script).where(episode).scalar_subquery(),
                "after_content": select(script_replacement(old_name, new_name))
                .where(episode)
                .scalar_subquery(),
            }
        )

    def for_episode(self, episode_id, offset, limit):
        return self.session.scalars(
            select(EpisodeScriptRevision)
            .options(
                load_only(
                    EpisodeScriptRevision.id,
                    EpisodeScriptRevision.episode_id,
                    EpisodeScriptRevision.before_version,
                    EpisodeScriptRevision.after_version,
                    EpisodeScriptRevision.source,
                    EpisodeScriptRevision.created_at,
                )
            )
            .where(EpisodeScriptRevision.episode_id == episode_id)
            .order_by(EpisodeScriptRevision.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()

    def detail(self, episode_id, revision_id):
        return self.session.scalar(
            select(EpisodeScriptRevision).where(
                EpisodeScriptRevision.id == revision_id,
                EpisodeScriptRevision.episode_id == episode_id,
            )
        )
