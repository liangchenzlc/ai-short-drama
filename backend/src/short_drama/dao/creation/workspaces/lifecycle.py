from sqlalchemy import select

from short_drama.dao.base import BaseDAO
from short_drama.domain import Project, ProjectWorkspace, StoryDocument, WorkspaceSettings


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

    def create_settings(self, workspace_id, audit):
        self.session.add(WorkspaceSettings(workspace_id=workspace_id, **audit))
        self.session.flush()

    def create_story_document(self, workspace_id, audit):
        self.session.add(StoryDocument(workspace_id=workspace_id, **audit))
        self.session.flush()
