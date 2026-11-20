from sqlalchemy import select

from short_drama.db.access.policies.native_restore_access import native_restore_scope
from short_drama.domain import Asset, Episode, ShotAsset, ShotScript
from short_drama.domain.creation.subjects.subject import Subject


class StandardUndoDAO:
    def __init__(self, session):
        self.session = session

    def row(self, workspace_id, kind, identifier, *, deleted=False):
        model = {"episode": Episode, "subject": Subject, "asset": Asset, "shot": ShotScript}[kind]
        with native_restore_scope(
            self.session, workspace_id, model.__tablename__, [identifier] if deleted else []
        ):
            return self.session.scalar(
                select(model)
                .where(model.id == int(identifier), model.workspace_id == int(workspace_id))
                .with_for_update()
                .execution_options(populate_existing=True)
            )

    def dependents(self, kind, identifier):
        if kind == "subject":
            return [
                ("asset", str(value))
                for value in self.session.scalars(
                    select(Asset.id).where(
                        Asset.subject_id == int(identifier), Asset.deleted_at.is_(None)
                    )
                )
            ]
        if kind == "episode":
            query = select(ShotScript.id).where(
                ShotScript.episode_id == int(identifier), ShotScript.deleted_at.is_(None)
            )
        elif kind == "asset":
            query = (
                select(ShotScript.id)
                .join(ShotAsset, ShotAsset.shot_id == ShotScript.id)
                .where(ShotAsset.asset_id == int(identifier), ShotScript.deleted_at.is_(None))
            )
        else:
            return []
        return [("shot", str(value)) for value in self.session.scalars(query)]
