"""Account ownership is the sole boundary of persistent memory."""

from dataclasses import dataclass

from sqlalchemy import and_, select

from short_drama.domain.assistant.memory.memory import AgentMemoryItem


@dataclass(frozen=True)
class MemoryScopeContext:
    owner_user_id: int


class AgentMemoryDAO:
    def __init__(self, session):
        self.session = session

    def permitted(self, scope, *, active=True):
        return and_(
            AgentMemoryItem.owner_user_id == scope.owner_user_id,
            AgentMemoryItem.state == "active" if active else True,
        )

    def rows(self, scope, *, active=True):
        return select(AgentMemoryItem).where(self.permitted(scope, active=active))

    def item(self, identifier, owner, *, lock=False):
        query = select(AgentMemoryItem).where(
            AgentMemoryItem.id == identifier,
            AgentMemoryItem.owner_user_id == owner,
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.session.scalar(query)

    def core_rows(self, scope, *, limit=40):
        return self.session.scalars(
            self.rows(scope, active=True)
            .order_by(
                AgentMemoryItem.pinned.desc(),
                AgentMemoryItem.updated_at.desc(),
                AgentMemoryItem.id.desc(),
            )
            .limit(limit)
        ).all()
