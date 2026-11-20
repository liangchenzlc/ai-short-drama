from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("outcome", ["idle", "sent", "failed"])
def test_publish_tick_settles_only_claimed_publication(outcome):
    from short_drama.tasks.runtime.publisher import publish_tick

    publication = {"task_id": 12, "version": 4, "kind": "image", "token": "lease"}
    claimed, results, deliveries = [], [], []

    def claim():
        claimed.append(True)
        return None if outcome == "idle" else publication

    def send(item):
        deliveries.append(item)
        if outcome == "failed":
            raise RuntimeError("Broker unavailable")

    store = SimpleNamespace(claim_publish=claim, publish_result=lambda **item: results.append(item))
    assert publish_tick(store, send) is (outcome != "idle")
    assert claimed == [True]
    assert deliveries == ([] if outcome == "idle" else [publication])
    assert results == ([] if outcome == "idle" else [{**publication, "success": outcome == "sent"}])


@pytest.mark.parametrize("send_fails", [False, True])
def test_publication_receipt_failure_is_not_acknowledged(send_fails):
    from short_drama.tasks.runtime.publisher import publish_tick

    def send(_):
        if send_fails:
            raise RuntimeError("Broker unavailable")

    def settle(**_):
        raise ValueError("Receipt unavailable")

    store = SimpleNamespace(claim_publish=lambda: {"run_id": 12}, publish_result=settle)
    with pytest.raises(ValueError, match="Receipt unavailable"):
        publish_tick(store, send)


@pytest.mark.parametrize("kind", ["generation", "agent", "memory"])
@pytest.mark.parametrize("returned", [False, True])
def test_rabbit_publication_preserves_routing_durability_and_reports_returns(
    monkeypatch, kind, returned
):
    from short_drama.agent.coordinator.publisher import agent_sender
    from short_drama.core.config import Settings
    from short_drama.tasks.runtime import publisher

    settings = Settings(_env_file=None, generation_queue_namespace="unit_publication")
    if kind == "generation":
        sender = publisher.generation_sender(settings)
        publication = {"task_id": 12, "version": 4, "kind": "image", "token": "PRIVATE"}
        name, route, queue_name, error = (
            "short_drama.execute_generation",
            "image",
            "unit_publication.tasks.ai.image",
            "Unroutable generation action",
        )
    else:
        name = (
            "short_drama.execute_agent" if kind == "agent" else "short_drama.maintain_agent_memory"
        )
        id_key = "run_id" if kind == "agent" else "job_id"
        sender = agent_sender(settings, task_name=name, id_key=id_key)
        publication = {id_key: 12, "version": 4, "token": "PRIVATE"}
        route, queue_name, error = (
            "agent",
            "unit_publication.tasks.agent",
            "Unroutable Agent action",
        )
    sent, callbacks, declared, connected = [], {}, [], []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def ensure_connection(self, max_retries):
            connected.append(max_retries)

        def channel(self):
            return "channel"

    class DeadQueue:
        def __init__(self, name, **kwargs):
            declared.append((name, kwargs))

        def __call__(self, channel):
            return self

        def declare(self):
            pass

    def producer(channel, on_return):
        callbacks["on_return"] = on_return
        return "producer"

    def create_message(task_id, task_name, args, kwargs):
        assert args == ["12", "4"] and kwargs == {}
        assert task_name == name
        return {"args": args}

    def send_message(producer, task_name, message, **kwargs):
        sent.append(kwargs)
        if returned:
            callbacks["on_return"]()

    monkeypatch.setattr(publisher, "Queue", DeadQueue)
    monkeypatch.setattr(publisher, "Producer", producer)
    sender.app = SimpleNamespace(
        connection_for_write=Connection,
        amqp=SimpleNamespace(create_task_message=create_message, send_task_message=send_message),
    )
    if returned:
        with pytest.raises(RuntimeError, match=f"^{error}$"):
            sender(publication)
    else:
        sender(publication)
    assert connected == [0]
    assert declared[0][0] == queue_name + ".dead"
    assert declared[0][1]["routing_key"] == route
    assert declared[0][1]["durable"] is True
    assert len(sent) == 1
    assert sent[0] == {
        "exchange": "unit_publication.tasks",
        "routing_key": route,
        "queue": sender.queue(publication),
        "mandatory": True,
        "retry": False,
        "delivery_mode": 2,
        "confirm_timeout": 5,
        "timeout": 5,
    }
