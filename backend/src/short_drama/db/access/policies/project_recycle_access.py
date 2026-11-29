"""Only the owner can read archived project rows for listing or exact restoration."""

from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ProjectRecycleScope:
    project_id: int | None


@contextmanager
def accessing_archived_projects(session: Session, project_id: int | None = None):
    key = "project_recycle_scope"
    previous = session.info.get(key)
    session.info[key] = ProjectRecycleScope(project_id)
    try:
        yield
    finally:
        if previous is None:
            session.info.pop(key, None)
        else:
            session.info[key] = previous
