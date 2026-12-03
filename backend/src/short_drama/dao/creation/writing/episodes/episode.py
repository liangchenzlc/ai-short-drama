from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import load_only

from short_drama.dao.base import BaseDAO
from short_drama.domain import AgentDirectorPlan, Episode, Project, ProjectWorkspace, ShotScript
from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.tasks.task import AgentTask


class EpisodeDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, Episode)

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
            statement = statement.options(
                load_only(Episode.id, Episode.workspace_id, Episode.shots_version)
            )
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def summaries(self, workspace_id, offset, limit, *, identifiers=None):
        saved_plan = (
            select(AgentDirectorPlan.task_id)
            .join(AgentTask, AgentTask.id == AgentDirectorPlan.task_id)
            .join(AgentConversation, AgentConversation.id == AgentTask.conversation_id)
            .join(ProjectWorkspace, ProjectWorkspace.project_id == AgentConversation.project_id)
            .where(
                ProjectWorkspace.id == workspace_id,
                AgentConversation.status == "active",
                AgentTask.execution_target["episode_id"].as_string() == cast(Episode.id, String),
            )
            .exists()
        )
        native_shots = (
            select(ShotScript.id)
            .where(
                ShotScript.episode_id == Episode.id,
                ShotScript.deleted_at.is_(None),
            )
            .exists()
        )
        return (
            self.session.execute(
                select(
                    Episode.id,
                    Episode.position,
                    Episode.title,
                    func.substr(Episode.outline, 1, 120).label("outline_excerpt"),
                    (func.char_length(Episode.outline) > 0).label("has_outline"),
                    (func.char_length(Episode.script) > 0).label("has_script"),
                    or_(saved_plan, native_shots).label("has_storyboard"),
                    Episode.row_version,
                    Episode.shots_version,
                )
                .where(Episode.workspace_id == workspace_id, Episode.deleted_at.is_(None))
                .where(Episode.id.in_(identifiers) if identifiers is not None else True)
                .order_by(Episode.position, Episode.id)
                .offset(offset)
                .limit(limit)
            )
            .mappings()
            .all()
        )

    def count_active(self, workspace_id, *, identifiers=None):
        return self.session.scalar(
            select(func.count())
            .select_from(Episode)
            .where(Episode.workspace_id == workspace_id, Episode.deleted_at.is_(None))
            .where(Episode.id.in_(identifiers) if identifiers is not None else True)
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
                        Episode.row_version,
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
