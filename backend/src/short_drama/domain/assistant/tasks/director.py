"""A single persisted shooting plan and its pending admission queue per assistant task."""

from datetime import datetime

from sqlalchemy import CheckConstraint, Index
from sqlalchemy.orm import Mapped

from short_drama.domain.assistant.columns import _fk, _id, _json, _time
from short_drama.domain.base import Base
from short_drama.domain.options import OPTIONS


class AgentDirectorPlan(Base):
    __tablename__ = "agent_director_plans"

    task_id: Mapped[int] = _id()
    document: Mapped[dict] = _json()
    queued_at: Mapped[datetime | None] = _time(nullable=True)

    __table_args__ = (
        _fk(["task_id"], "agent_tasks", name="fk_director_plans_task"),
        Index("idx_director_plans_queue", "queued_at", "task_id"),
        CheckConstraint("JSON_TYPE(document) = 'OBJECT'", name="ck_director_plans_document"),
        OPTIONS,
    )
