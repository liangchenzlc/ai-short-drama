"""Read actual protected model receipts; the observer never sends or alters a model request."""

from sqlalchemy import select

from short_drama.ai.gateway.transport import SafeTransport
from short_drama.domain.assistant.execution.models import AgentTurn


class RunLedgerObservation:
    def __init__(self, factory, settings):
        self.factory, self.transport = factory, SafeTransport(settings)

    @property
    def inputs(self):
        with self.factory() as session:
            return list(session.scalars(select(AgentTurn.request_messages)))

    @property
    def outputs(self):
        with self.factory() as session:
            turns = session.scalars(select(AgentTurn).order_by(AgentTurn.id)).all()
            return [
                {"source": turn.usage.get("source"), "usage": turn.usage, "status": turn.status}
                for turn in turns
            ]

    @property
    def usage(self):
        return [item["usage"] for item in self.outputs]
