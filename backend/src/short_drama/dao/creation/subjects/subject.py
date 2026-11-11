from sqlalchemy import LargeBinary, cast, func, select
from sqlalchemy.orm import load_only

from short_drama.dao.base import BaseDAO
from short_drama.domain import Asset, Episode, Project, ProjectWorkspace, Subject


class SubjectDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, Subject)

    def for_workspace(self, workspace_id, subject_id, *, for_update=False, with_text=True):
        statement = (
            select(Subject)
            .where(Subject.workspace_id == workspace_id, Subject.id == subject_id)
            .execution_options(populate_existing=True)
        )
        if not with_text:
            statement = statement.options(load_only(Subject.id, Subject.workspace_id, Subject.name))
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def for_name(self, workspace_id, kind, key, *, exclude_id=None):
        statement = select(Subject.id, Subject.archived_at).where(
            Subject.workspace_id == workspace_id, Subject.kind == kind, Subject.name_key == key
        )
        if exclude_id is not None:
            statement = statement.where(Subject.id != exclude_id)
        return self.session.execute(statement).one_or_none()

    def list_for_workspace(self, workspace_id, kind, archived, offset, limit):
        return list(
            self.session.scalars(
                select(Subject)
                .where(*self._filters(workspace_id, kind, archived))
                .order_by(Subject.id)
                .offset(offset)
                .limit(limit)
            )
        )

    def count_for_workspace(self, workspace_id, kind, archived):
        return self.session.scalar(
            select(func.count())
            .select_from(Subject)
            .where(*self._filters(workspace_id, kind, archived))
        )

    def bound_asset_count(self, workspace_id, subject_id):
        return self.session.scalar(
            select(func.count(Asset.id)).where(
                Asset.workspace_id == workspace_id,
                Asset.subject_id == subject_id,
                Asset.deleted_at.is_(None),
            )
        )

    def script_match_episode_count(self, workspace_id, name):
        return self.session.scalar(
            select(func.count(Episode.id)).where(*self._script_match(workspace_id, name))
        )

    def script_matches(self, workspace_id, name):
        return self.session.scalars(
            select(Episode)
            .where(*self._script_match(workspace_id, name))
            .order_by(Episode.position, Episode.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()

    @staticmethod
    def _script_match(workspace_id, name):
        # INSTR has no wildcard syntax; binary operands preserve JS includes semantics
        # under MySQL's otherwise case/accent-insensitive default text collation.
        return (
            Episode.workspace_id == workspace_id,
            Episode.deleted_at.is_(None),
            func.instr(cast(Episode.script, LargeBinary), cast(name.encode("utf-8"), LargeBinary))
            > 0,
        )

    def creation(self, key):
        subjects = Subject.__table__.alias("subject_creation")
        workspaces = ProjectWorkspace.__table__.alias("subject_creation_workspace")
        return (
            self.session.execute(
                select(subjects.c.id, subjects.c.workspace_id, subjects.c.creation_hash)
                .select_from(Project)
                .join(workspaces, workspaces.c.project_id == Project.id)
                .join(subjects, subjects.c.workspace_id == workspaces.c.id)
                .where(subjects.c.creation_key == key)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )

    @staticmethod
    def _filters(workspace_id, kind, archived):
        conditions = [
            Subject.workspace_id == workspace_id,
            Subject.archived_at.is_not(None) if archived else Subject.archived_at.is_(None),
        ]
        if kind is not None:
            conditions.append(Subject.kind == kind)
        return conditions
