from sqlalchemy import select

from short_drama.dao.base import BaseDAO
from short_drama.domain import StoryDocument


class StoryDocumentDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, StoryDocument)

    def for_workspace(self, workspace_id, *, for_update=False):
        statement = (
            select(StoryDocument)
            .where(StoryDocument.workspace_id == workspace_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)
