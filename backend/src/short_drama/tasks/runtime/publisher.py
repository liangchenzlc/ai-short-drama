"""Publish one current action with confirms and mandatory return handling."""

from uuid import uuid4

from kombu import Producer, Queue

from short_drama.service.generations.runtime.lifecycle import TaskRuntimeService
from short_drama.tasks.celery_app import make_celery, topology


class RabbitSender:
    def __init__(self, settings, *, queue, routing_key, task_name, args, unroutable_message):
        self.queue, self.routing_key, self.task_name = queue, routing_key, task_name
        self.args, self.unroutable_message = args, unroutable_message
        self.app = make_celery(settings)
        self.exchange, self.dead_exchange, _queues = topology(settings)

    def __call__(self, publication):
        queue, routing_key = self.queue(publication), self.routing_key(publication)
        returned = []
        with self.app.connection_for_write() as connection:
            connection.ensure_connection(max_retries=0)
            channel = connection.channel()
            Queue(
                f"{queue.name}.dead",
                exchange=self.dead_exchange,
                routing_key=routing_key,
                durable=True,
            )(channel).declare()
            producer = Producer(channel, on_return=lambda *args: returned.append(True))
            message = self.app.amqp.create_task_message(
                uuid4().hex,
                self.task_name,
                args=self.args(publication),
                kwargs={},
            )
            self.app.amqp.send_task_message(
                producer,
                self.task_name,
                message,
                exchange=self.exchange.name,
                routing_key=routing_key,
                queue=queue,
                mandatory=True,
                retry=False,
                delivery_mode=2,
                confirm_timeout=5,
                timeout=5,
            )
            if returned:
                raise RuntimeError(self.unroutable_message)


def generation_sender(settings):
    _exchange, _dead_exchange, queues = topology(settings)
    return RabbitSender(
        settings,
        queue=lambda publication: queues[publication["kind"]],
        routing_key=lambda publication: publication["kind"],
        task_name="short_drama.execute_generation",
        args=lambda publication: [str(publication["task_id"]), str(publication["version"])],
        unroutable_message="Unroutable generation action",
    )


def publish_tick(store, send) -> bool:
    publication = store.claim_publish()
    if publication is None:
        return False
    try:
        send(publication)
    except Exception:
        store.publish_result(**publication, success=False)
    else:
        store.publish_result(**publication, success=True)
    return True


class Publisher:
    def __init__(self, factory, settings, send=None):
        self.store = TaskRuntimeService(factory, settings)
        self.send = send or generation_sender(settings)

    def tick(self):
        return publish_tick(self.store, self.send)
