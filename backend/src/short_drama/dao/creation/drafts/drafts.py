from sqlalchemy import select

from short_drama.dao.base import BaseDAO
from short_drama.domain import Asset, ShotScript
from short_drama.domain.creation.drafts.drafts import UserCreationDraft


class UserCreationDraftDAO(BaseDAO):
    model = UserCreationDraft

    def __init__(self, session):
        super().__init__(session, self.model)

    def scoped(self, user_id, workspace_id, object_id, purpose, *, for_update=False):
        query = self._scoped(user_id, workspace_id, [object_id], purpose)
        return self.session.scalar(query.with_for_update() if for_update else query)

    def scoped_batch(self, user_id, workspace_id, object_ids, purpose):
        return {
            row.object_id: row
            for row in self.session.scalars(
                self._scoped(user_id, workspace_id, object_ids, purpose)
            )
        }

    def _scoped(self, user_id, workspace_id, object_ids, purpose):
        return (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.workspace_id == workspace_id,
                self.model.object_id.in_(object_ids),
                self.model.purpose == purpose,
            )
            .execution_options(populate_existing=True)
        )

    def summaries(self, user_id, workspace_id, purpose, object_ids):
        if not object_ids:
            return {}
        return {
            row.object_id: {
                "prompt_summary": row.input_text[:240],
                "row_version": row.row_version,
                "settings_version": row.draft_version,
            }
            for row in self.session.execute(
                select(
                    self.model.object_id,
                    self.model.input_text,
                    self.model.row_version,
                    self.model.draft_version,
                ).where(
                    self.model.user_id == user_id,
                    self.model.workspace_id == workspace_id,
                    self.model.purpose == purpose,
                    self.model.object_id.in_(object_ids),
                )
            )
        }

    def object_for_scope(self, project_id, workspace_id, object_id, purpose, *, for_update=False):
        statement = self._scope_objects(project_id, workspace_id, [object_id], purpose)
        return self.session.scalar(statement.with_for_update() if for_update else statement)

    def objects_for_scope(self, project_id, workspace_id, object_ids, purpose):
        return {
            obj.id: obj
            for obj in self.session.scalars(
                self._scope_objects(project_id, workspace_id, object_ids, purpose)
            )
        }

    def _scope_objects(self, project_id, workspace_id, object_ids, purpose):
        model = Asset if purpose == "asset_image" else ShotScript
        return (
            select(model)
            .where(
                model.id.in_(object_ids),
                model.project_id == project_id,
                model.workspace_id == workspace_id,
                model.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )

    def owned(self, user_id, draft_id, *, for_update=False):
        statement = (
            select(self.model)
            .where(
                self.model.id == draft_id,
                self.model.user_id == user_id,
            )
            .execution_options(populate_existing=True)
        )
        return self.session.scalar(statement.with_for_update() if for_update else statement)
