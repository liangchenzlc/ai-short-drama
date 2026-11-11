from sqlalchemy import select

from short_drama.dao.base import BaseDAO
from short_drama.domain import WorkspaceSettings


class WorkspaceSettingsDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, WorkspaceSettings)

    def for_workspace(self, workspace_id, *, for_update=False):
        statement = (
            select(WorkspaceSettings)
            .where(WorkspaceSettings.workspace_id == workspace_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)
