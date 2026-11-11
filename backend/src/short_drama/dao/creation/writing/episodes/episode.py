from sqlalchemy import LargeBinary, cast, func, select
from sqlalchemy.orm import load_only
from sqlalchemy.orm.attributes import set_committed_value

from short_drama.dao.base import BaseDAO
from short_drama.domain import Episode, Project, ProjectWorkspace


class EpisodeDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, Episode)

    def replace_script(self, episode, changes, *, old_name, new_name):
        script = changes["script"]
        self.update(episode, changes | {"script": script_replacement(old_name, new_name)})
        # The caller validated this exact result while holding the project lock.
        set_committed_value(episode, "script", script)

    def for_workspace(self, workspace_id, episode_id, *, for_update=False, with_text=True):
        statement = (
            select(Episode)
            .where(
                Episode.id == episode_id,
                Episode.workspace_id == workspace_id,
                Episode.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
        if not with_text:
            statement = statement.options(load_only(Episode.id, Episode.workspace_id))
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def summaries(self, workspace_id, offset, limit):
        return (
            self.session.execute(
                select(
                    Episode.id,
                    Episode.position,
                    Episode.title,
                    func.substr(Episode.outline, 1, 120).label("outline_excerpt"),
                    (func.char_length(Episode.outline) > 0).label("has_outline"),
                    (func.char_length(Episode.script) > 0).label("has_script"),
                    Episode.row_version,
                    Episode.shots_version,
                )
                .where(Episode.workspace_id == workspace_id, Episode.deleted_at.is_(None))
                .order_by(Episode.position, Episode.id)
                .offset(offset)
                .limit(limit)
            )
            .mappings()
            .all()
        )

    def count_active(self, workspace_id):
        return self.session.scalar(
            select(func.count())
            .select_from(Episode)
            .where(Episode.workspace_id == workspace_id, Episode.deleted_at.is_(None))
        )

    def ordered_for_update(self, workspace_id):
        return list(
            self.session.scalars(
                select(Episode)
                .options(
                    load_only(
                        Episode.id,
                        Episode.workspace_id,
                        Episode.position,
                        Episode.created_by,
                        Episode.updated_by,
                    )
                )
                .where(Episode.workspace_id == workspace_id, Episode.deleted_at.is_(None))
                .order_by(Episode.position, Episode.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    def creation(self, key):
        # Keep only the caller's creation identity visible after logical deletion.
        # Project ownership still comes from the ordinary ORM predicate.
        episodes = Episode.__table__.alias("episode_creation")
        workspaces = ProjectWorkspace.__table__.alias("episode_creation_workspace")
        return (
            self.session.execute(
                select(
                    episodes.c.id,
                    episodes.c.workspace_id,
                    episodes.c.creation_hash,
                    episodes.c.deleted_at,
                )
                .select_from(Project)
                .join(workspaces, workspaces.c.project_id == Project.id)
                .join(episodes, episodes.c.workspace_id == workspaces.c.id)
                .where(episodes.c.creation_key == key)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )


def script_replacement(old_name, new_name):
    return func.replace(
        cast(Episode.script, LargeBinary),
        cast(old_name.encode("utf-8"), LargeBinary),
        cast(new_name.encode("utf-8"), LargeBinary),
    )
