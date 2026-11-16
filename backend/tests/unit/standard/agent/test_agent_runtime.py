import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from short_drama.agent.coordinator.recovery import recover
from short_drama.agent.runtime.delta_buffer import _DeltaBuffer
from short_drama.tasks.celery_app import agent_queue, make_celery, topology


@pytest.mark.parametrize(
    "failure,expected_calls,expected_code",
    [
        ("malformed", 2, "invalid_agent_tool_selection"),
        ("invalid_names", 3, "invalid_agent_tool_selection"),
        ("unrelated", 0, "agent_execution_error"),
        ("wrong_type", 0, "agent_execution_error"),
    ],
)
def test_selector_output_failure_has_a_safe_public_run_error(
    monkeypatch, failure, expected_calls, expected_code
):
    from langchain.agents import create_agent
    from langchain.agents.middleware import LLMToolSelectorMiddleware, ModelRetryMiddleware
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.tools import tool

    from short_drama.agent.runtime import executor
    from short_drama.agent.runtime.agent import assistant_middleware
    from short_drama.core.time import utcnow
    from short_drama.service.assistant.execution.run import read_run
    from tests.support.assistant_model import ScriptedModel

    @tool
    def lookup() -> str:
        """Look up a fact."""
        raise AssertionError("selector failure must not execute tools")

    reply = AIMessage(content="runtime__get_generation_policy\n{} PRIVATE_PROVIDER_CANARY")
    if failure == "invalid_names":
        reply = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "ToolSelectionResponse",
                    "id": "selection",
                    "args": {"tools": ["PRIVATE_PROVIDER_CANARY"]},
                }
            ],
        )
    model = ScriptedModel(replies=[reply] * 3)
    middleware = assistant_middleware(
        model=model,
        tools=[lookup],
        snapshot={"assistant_settings": {"tool_selector_prompt": "Select"}},
    )
    graph = create_agent(
        model,
        tools=[lookup],
        middleware=[
            item
            for item in middleware
            if isinstance(item, (LLMToolSelectorMiddleware, ModelRetryMiddleware))
        ],
    )
    now = utcnow()
    run = SimpleNamespace(
        id=1,
        conversation_id=2,
        status="running",
        phase="model",
        row_version=1,
        checkpoint={},
        model_config_id=3,
        config_snapshot={},
        error=None,
        usage={},
        budget={},
        created_at=now,
        updated_at=now,
        finished_at=None,
    )
    runtime = executor.AgentRuntime(None, None)

    def service(method, *args, **kwargs):
        if method == "claim":
            return SimpleNamespace(run_id=run.id)
        assert method == "finish"
        run.status, run.error = kwargs["status"], kwargs["error"]

    async def execute(claim):
        if failure == "unrelated":
            raise ValueError("PRIVATE_PROVIDER_CANARY internal validation")
        if failure == "wrong_type":
            raise TypeError(
                "LLMToolSelectorMiddleware: selection model returned a malformed response after "
                "1 retries PRIVATE_PROVIDER_CANARY"
            )
        await graph.ainvoke({"messages": [HumanMessage(content="Check policy")]})

    monkeypatch.setattr(runtime, "_service", service)
    monkeypatch.setattr(runtime, "_execute", execute)
    monkeypatch.setattr(executor, "cleanup_run", lambda *args: None)
    runtime.execute(run.id, 1)

    public = read_run(None, run, queue_position=0, stopping=False, waits={})
    assert public.status == "failed"
    assert public.error["code"] == expected_code
    assert "PRIVATE_PROVIDER_CANARY" not in str(public.error)
    if failure in {"malformed", "invalid_names"}:
        assert public.error["message"] == (
            "模型未能返回有效的工具选择，本次任务已停止。你的输入和已保存成果仍然保留。"
        )
    else:
        assert "系统错误" in public.error["message"]
    assert len(model.requests) == expected_calls


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("雨夜车站里相遇的两个陌生人", "雨夜车站里相遇的两个陌生"),
        ("雨夜车站悬疑", "雨夜车站悬疑"),
    ],
)
def test_automatic_conversation_titles_are_at_most_twelve_characters(text, expected):
    from short_drama.agent.runtime.executor import conversation_title, title_fallback

    assert conversation_title(text, "新对话") == expected
    assert title_fallback(text) == expected


def test_lease_renewal_jitter_does_not_cancel_valid_execution(caplog):
    from short_drama.agent.runtime.lease import run_with_lease
    from short_drama.core.time import utcnow

    attempts = []

    async def renew():
        attempts.append(True)
        if len(attempts) == 1:
            raise OSError("controlled renewal outage")
        return utcnow() + timedelta(seconds=1)

    async def exercise():
        async def graph():
            await asyncio.sleep(0.06)
            return "completed"

        return await run_with_lease(
            graph(), renew=renew, interval=0.01, lease_until=utcnow() + timedelta(seconds=1)
        )

    assert asyncio.run(exercise()) == "completed"
    assert len(attempts) >= 2
    assert any(
        "duration_ms=" in record.getMessage() and "remaining_ms=" in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.parametrize("failure", ["outage", "blocked"])
def test_lease_renewal_deadline_cancels_graph_and_is_recoverable(failure):
    from short_drama.agent.runtime.executor import recoverable_persistence_error
    from short_drama.agent.runtime.lease import LeaseRenewalUnavailable, run_with_lease
    from short_drama.core.time import utcnow

    cancelled = []

    async def graph():
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    async def renew():
        if failure == "blocked":
            await asyncio.sleep(10)
        raise OSError("controlled renewal failure")

    async def exercise():
        await run_with_lease(
            graph(), renew=renew, interval=0.01, lease_until=utcnow() + timedelta(seconds=0.08)
        )

    with pytest.raises(LeaseRenewalUnavailable) as caught:
        asyncio.run(exercise())
    assert cancelled == [True]
    assert recoverable_persistence_error(caught.value)


@pytest.mark.parametrize("boundary", ["lease", "stop"])
def test_confirmed_lease_loss_and_stop_preserve_cancellation_over_cleanup_errors(boundary):
    from short_drama.agent.core.access import LeaseLost
    from short_drama.agent.runtime.lease import run_with_lease
    from short_drama.core.time import utcnow

    async def graph():
        try:
            await asyncio.sleep(10)
        finally:
            raise RuntimeError("controlled graph cancellation cleanup failure")

    async def renew():
        return False if boundary == "lease" else utcnow() + timedelta(seconds=1)

    class Sandbox:
        async def cancel(self):
            raise OSError("controlled sandbox cancellation failure")

    checks = []

    async def control():
        checks.append(True)
        if len(checks) == 1:
            raise OSError("controlled read jitter")
        return False

    async def exercise():
        await run_with_lease(
            graph(),
            renew=renew,
            interval=0.01,
            lease_until=utcnow() + timedelta(seconds=1),
            sandbox=Sandbox(),
            control=control if boundary == "stop" else None,
            control_interval=0.01,
        )

    with pytest.raises(LeaseLost):
        asyncio.run(exercise())


def test_external_cancellation_is_not_reported_as_lease_loss():
    from short_drama.agent.runtime.lease import run_with_lease
    from short_drama.core.time import utcnow

    async def exercise():
        async def renew():
            return utcnow() + timedelta(seconds=1)

        task = asyncio.create_task(
            run_with_lease(
                asyncio.sleep(10),
                renew=renew,
                interval=0.5,
                lease_until=utcnow() + timedelta(seconds=1),
            )
        )
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(exercise())


def test_already_expired_claim_never_starts_local_execution():
    from short_drama.agent.runtime.lease import LeaseRenewalUnavailable, run_with_lease
    from short_drama.core.time import utcnow

    started = []

    async def graph():
        started.append(True)
        return "must not execute"

    async def renew():
        raise AssertionError("expired claim cannot renew")

    async def exercise():
        await run_with_lease(
            graph(), renew=renew, interval=1, lease_until=utcnow() - timedelta(seconds=1)
        )

    with pytest.raises(LeaseRenewalUnavailable):
        asyncio.run(exercise())
    assert started == []


def test_agent_disabled_keeps_workspace_maintenance_and_skips_new_decisions(monkeypatch):
    from short_drama.agent.sandbox import workspace

    cleaned = []
    monkeypatch.setattr(workspace, "cleanup_terminal_runs", lambda *args: cleaned.append(args))
    settings = SimpleNamespace(agent_enabled=False)
    assert recover(None, settings) == 0
    assert cleaned == [(None, settings, 100)]
    from short_drama.service.assistant.execution.run import AgentRunService

    assert AgentRunService(None, settings).claim(1, 1) is None


def test_worker_dispatches_agent_delivery_to_framework_runtime(monkeypatch):
    from short_drama.tasks.assistant import agent_worker

    factory, settings = object(), object()
    deliveries = []

    class Runtime:
        def __init__(self, received_factory, received_settings):
            assert received_factory is factory and received_settings is settings

        def execute(self, run_id, message_version):
            deliveries.append((run_id, message_version))

    monkeypatch.setattr(agent_worker, "runtime", lambda: (factory, settings))
    monkeypatch.setattr(agent_worker, "AgentRuntime", Runtime)
    agent_worker.execute_agent.run("12", "3")
    assert deliveries == [("12", "3")]


def test_agent_queue_is_distinct_and_uses_confirmed_no_retry_transport():
    from short_drama.core.config import Settings

    settings = Settings(
        auth_enabled=False, agent_enabled=False, generation_queue_namespace="test_agent"
    )
    _exchange, _dead, native = topology(settings)
    queue = agent_queue(settings)
    assert queue.name not in {item.name for item in native.values()}
    assert queue.routing_key == "agent"
    assert queue.queue_arguments["x-dead-letter-routing-key"] == "agent"
    app = make_celery(settings)
    assert app.conf.task_publish_retry is False
    assert app.conf.broker_transport_options["confirm_publish"] is True
    assert "short_drama.tasks.assistant.agent_worker" in app.conf.include


def test_stream_display_preserves_gateway_redaction_without_a_second_replace():
    class Store:
        def __init__(self):
            self.parts = []

        def save_delta(self, claim, delta, offset):
            self.parts.append((delta, offset))
            return True

    store = Store()
    buffer = _DeltaBuffer(store, None)
    for chunk in ("A ", "[redacted]", " is safe", "."):
        buffer.add(chunk)
    buffer.add("", final=True)
    assert "".join(item[0] for item in store.parts) == "A [redacted] is safe."
