"""Agent-only durable RabbitMQ publication, fenced by the Run message version."""

import logging

from short_drama.agent.runtime.publishing import RuntimePublishing
from short_drama.tasks.celery_app import agent_queue
from short_drama.tasks.runtime.publisher import RabbitSender, publish_tick


def agent_sender(settings, *, task_name="short_drama.execute_agent", id_key="run_id"):
    queue = agent_queue(settings)
    return RabbitSender(
        settings,
        queue=lambda publication: queue,
        routing_key=lambda publication: "agent",
        task_name=task_name,
        args=lambda publication: [str(publication[id_key]), str(publication["version"])],
        unroutable_message="Unroutable Agent action",
    )


class AgentPublisher:
    def __init__(self, factory, settings, send=None):
        self.store = RuntimePublishing(factory, settings)
        self.send = send or agent_sender(settings)

    def tick(self):
        return publish_tick(self.store, self.send)

    def run(self, stop):
        # Only poll the Agent outbox here; media reconciliation and cleanup may block for seconds.
        while not stop.is_set():
            try:
                if not self.tick():
                    stop.wait(0.2)
            except Exception as error:
                logging.getLogger(__name__).error(
                    "Agent outbox unavailable: %s", type(error).__name__
                )
                stop.wait(1)
