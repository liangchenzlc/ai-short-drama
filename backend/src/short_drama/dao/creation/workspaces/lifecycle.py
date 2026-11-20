from sqlalchemy import func, select

from short_drama.dao.base import BaseDAO
from short_drama.domain import (
    Asset,
    Episode,
    Project,
    ProjectSoundMode,
    ProjectWorkspace,
    ShotScript,
    StoryDocument,
    Subject,
    WorkspaceSettings,
)


class WorkspaceDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, ProjectWorkspace)

    def project(self, project_id, *, for_update=False):
        statement = (
            select(Project)
            .where(
                Project.id == project_id,
                Project.archived_at.is_(None),
                Project.workspace_mode == "standard",
            )
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def for_project(self, project_id, workspace_id, *, for_update=False):
        statement = (
            select(ProjectWorkspace)
            .where(
                ProjectWorkspace.id == workspace_id,
                ProjectWorkspace.project_id == project_id,
                ProjectWorkspace.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def create_settings(self, workspace_id, audit, values=None):
        self.session.add(WorkspaceSettings(workspace_id=workspace_id, **(values or {}), **audit))
        self.session.flush()

    def create_story_document(self, workspace_id, audit):
        self.session.add(StoryDocument(workspace_id=workspace_id, **audit))
        self.session.flush()

    def create_sound_mode(self, workspace):
        self.session.add(
            ProjectSoundMode(
                workspace_id=workspace.id,
                project_id=workspace.project_id,
                mode="native",
                row_version=1,
            )
        )
        self.session.flush()

    def creation(self, key):
        workspaces = ProjectWorkspace.__table__.alias("workspace_creation")
        return (
            self.session.execute(
                select(
                    workspaces.c.id,
                    workspaces.c.project_id,
                    workspaces.c.creation_hash,
                    workspaces.c.deleted_at,
                )
                .select_from(Project)
                .join(workspaces, workspaces.c.project_id == Project.id)
                .where(workspaces.c.creation_key == key)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )

    def next_sequence(self, project_id):
        workspaces = ProjectWorkspace.__table__.alias("workspace_sequence")
        maximum = self.session.scalar(
            select(func.max(workspaces.c.sequence))
            .select_from(Project)
            .join(workspaces, workspaces.c.project_id == Project.id)
            .where(Project.id == project_id)
        )
        return (maximum or 0) + 1

    def archives(self, project, offset, limit):
        return list(
            self.session.scalars(
                select(ProjectWorkspace)
                .where(*self._archive_conditions(project))
                .order_by(ProjectWorkspace.sequence.desc(), ProjectWorkspace.id.desc())
                .offset(offset)
                .limit(limit)
            )
        )

    def archive_count(self, project):
        return self.session.scalar(
            select(func.count())
            .select_from(ProjectWorkspace)
            .where(*self._archive_conditions(project))
        )

    @staticmethod
    def _archive_conditions(project):
        return (
            ProjectWorkspace.project_id == project.id,
            ProjectWorkspace.id != project.active_workspace_id,
            ProjectWorkspace.archived_at.is_not(None),
            ProjectWorkspace.deleted_at.is_(None),
        )

    def content_counts(self, workspace_ids):
        counts = {
            identifier: {"episode_count": 0, "subject_count": 0, "asset_count": 0, "shot_count": 0}
            for identifier in workspace_ids
        }
        if not workspace_ids:
            return counts
        for model, field, active in (
            (Episode, "episode_count", Episode.deleted_at.is_(None)),
            (Subject, "subject_count", Subject.archived_at.is_(None)),
            (Asset, "asset_count", Asset.deleted_at.is_(None)),
            (ShotScript, "shot_count", ShotScript.deleted_at.is_(None)),
        ):
            statement = select(model.workspace_id, func.count()).where(
                model.workspace_id.in_(workspace_ids), active
            )
            if model is ShotScript:
                statement = statement.join(Episode, Episode.id == ShotScript.episode_id).where(
                    Episode.deleted_at.is_(None)
                )
            for identifier, count in self.session.execute(statement.group_by(model.workspace_id)):
                counts[identifier][field] = count
        return counts
