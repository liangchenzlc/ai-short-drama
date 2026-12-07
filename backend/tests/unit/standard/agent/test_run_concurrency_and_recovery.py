import asyncio
import threading
import time
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import ToolMessage

from short_drama.agent.coordinator.recovery import (
    MAX_LEASE_RECOVERIES_PER_CHECKPOINT,
    recover,
)
from short_drama.agent.resources.graph import GraphResources
from short_drama.agent.runtime.context import RuntimeContext
from short_drama.agent.runtime.middleware import ExecutionMiddleware
from short_drama.core.time import utcnow


def _context(factory, *, tool_slots=4):
    return RuntimeContext(
        owner_id=1,
        task_id=2,
        run_id=3,
        root_scope_id=4,
        fence=(1, "tok"),
        factory=factory,
        settings=SimpleNamespace(agent_enabled=True, agent_lease_seconds=180),
        root_tool_lookup=lambda _name: None,
        scopes=None,
        tool_slots=asyncio.Semaphore(tool_slots),
    )


def test_locked_session_serializes_concurrent_db_checkouts():
    active = 0
    peak = 0
    guard = threading.Lock()

    class CountingFactory:
        @contextmanager
        def begin(self):
            nonlocal active, peak
            with guard:
                active += 1
                peak = max(peak, active)
            try:
                time.sleep(0.01)
                yield object()
            finally:
                with guard:
                    active -= 1

    context = _context(CountingFactory())
    errors = []

    def worker():
        try:
            with context.locked_session():
                time.sleep(0.005)
        except Exception as error:  # pragma: no cover - test assertion guard
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    assert peak == 1


def test_tool_slots_bounds_parallel_tools_and_avoids_subtask_deadlock():
    context = _context(factory=None, tool_slots=4)
    middleware = ExecutionMiddleware(resources=SimpleNamespace())

    active = 0
    peak = 0

    async def fake_execute(request, _handler):
        nonlocal active, peak
        name = request.tool_call["name"]
        if name == "task":
            child_req = SimpleNamespace(
                tool_call={"id": "child", "name": "workbench__read_image_content", "args": {}},
                runtime=SimpleNamespace(context=context),
                state={},
            )
            return await middleware.awrap_tool_call(child_req, _handler)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1
        return ToolMessage(content="{}", name=name, tool_call_id=request.tool_call["id"])

    async def scenario():
        with patch.object(ExecutionMiddleware, "_execute_tool_call", side_effect=fake_execute):
            requests = [
                SimpleNamespace(
                    tool_call={"id": f"c{i}", "name": "workbench__read_image_content", "args": {}},
                    runtime=SimpleNamespace(context=context),
                    state={},
                )
                for i in range(12)
            ]
            # 额外混合 4 个并发 task 子图调用，验证不会与内部工具发生信号量死锁。
            requests.extend(
                SimpleNamespace(
                    tool_call={"id": f"t{i}", "name": "task", "args": {}},
                    runtime=SimpleNamespace(context=context),
                    state={},
                )
                for i in range(4)
            )
            results = await asyncio.gather(
                *(middleware.awrap_tool_call(req, None) for req in requests)
            )
            return results

    results = asyncio.run(scenario())
    assert len(results) == 16
    assert peak == 4


def test_graph_resources_resolver_initializes_once_under_concurrency():
    created = 0
    barrier = threading.Barrier(12)

    def build_resolver():
        nonlocal created
        time.sleep(0.01)
        created += 1
        return object()

    resources = GraphResources(
        _context(factory=None),
        snapshot={
            "service_type": "text",
            "base_url": "https://api.openai.com/v1",
            "model_key": "gpt-4o",
        },
        resolver_factory=build_resolver,
    )
    instances = []

    def worker():
        barrier.wait()
        instances.append(resources.resolver())

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert created == 1
    assert len({id(item) for item in instances}) == 1


def test_recover_stops_infinite_loop_after_max_attempts_on_same_checkpoint():
    now = utcnow()
    run = SimpleNamespace(
        id=9001,
        status="running",
        cancel_requested=0,
        lease_token="tok",
        lease_until=now - timedelta(seconds=10),
        checkpoint={"lease_recovery": {"checkpoint_id": "cp-stuck", "attempts": 3}},
        message_version=5,
        message_status="idle",
        next_run_at=None,
        updated_at=now,
        row_version=1,
    )
    project = SimpleNamespace(id=1)
    conversation = SimpleNamespace(id=2)

    class FakeSession:
        def __init__(self):
            self._scalars_calls = 0

        def scalars(self, _stmt):
            self._scalars_calls += 1
            if self._scalars_calls == 1:
                return SimpleNamespace(all=lambda: [run.id])
            return SimpleNamespace(all=lambda: [])

        def scalar(self, _stmt):
            return "cp-stuck"

    class FakeFactory:
        @contextmanager
        def begin(self):
            yield FakeSession()

    settings = SimpleNamespace(agent_enabled=True, agent_lease_seconds=180)
    calls = []

    with (
        patch("short_drama.agent.sandbox.workspace.cleanup_terminal_runs"),
        patch(
            "short_drama.agent.coordinator.recovery.lock_run",
            return_value=(project, conversation, run),
        ),
        patch("short_drama.agent.coordinator.recovery.may_decide", return_value=True),
        patch(
            "short_drama.agent.coordinator.recovery.settle_interrupted_locked",
            side_effect=lambda *args, **kwargs: calls.append(("settle", args[3])),
        ),
        patch(
            "short_drama.agent.coordinator.recovery.finish_locked",
            side_effect=lambda *args, **kwargs: calls.append(("finish", args[3], args[4])) or True,
        ),
        patch(
            "short_drama.agent.coordinator.recovery.finish_trace_locked",
            side_effect=lambda *args, **kwargs: calls.append(("trace",)),
        ),
        patch(
            "short_drama.agent.coordinator.recovery.finalize_deletion_locked",
            side_effect=lambda *args, **kwargs: calls.append(("finalize",)),
        ),
        patch(
            "short_drama.agent.coordinator.recovery.mark_scheduled",
            side_effect=lambda *args, **kwargs: calls.append(("schedule",)),
        ),
        patch(
            "short_drama.service.assistant.execution.waiting.collect_ready_waits", return_value=0
        ),
    ):
        count = recover(FakeFactory(), settings)

    assert MAX_LEASE_RECOVERIES_PER_CHECKPOINT == 3
    assert count == 1
    assert ("settle", "agent_execution_error") in calls
    assert ("finish", "failed", {"code": "agent_execution_error"}) in calls
    assert ("schedule",) not in calls


def test_recover_resets_attempt_counter_when_checkpoint_advances():
    now = utcnow()
    run = SimpleNamespace(
        id=9002,
        status="running",
        cancel_requested=0,
        lease_token="tok",
        lease_until=now - timedelta(seconds=10),
        checkpoint={
            "model_connections": {"x": 1},
            "lease_recovery": {"checkpoint_id": "cp-old", "attempts": 3},
        },
        message_version=5,
        message_status="idle",
        next_run_at=None,
        updated_at=now,
        row_version=1,
    )
    project = SimpleNamespace(id=1)
    conversation = SimpleNamespace(id=2)

    class FakeSession:
        def __init__(self):
            self._scalars_calls = 0

        def scalars(self, _stmt):
            self._scalars_calls += 1
            if self._scalars_calls == 1:
                return SimpleNamespace(all=lambda: [run.id])
            return SimpleNamespace(all=lambda: [])

        def scalar(self, _stmt):
            return "cp-new"

    class FakeFactory:
        @contextmanager
        def begin(self):
            yield FakeSession()

    settings = SimpleNamespace(agent_enabled=True, agent_lease_seconds=180)
    scheduled = []

    with (
        patch("short_drama.agent.sandbox.workspace.cleanup_terminal_runs"),
        patch(
            "short_drama.agent.coordinator.recovery.lock_run",
            return_value=(project, conversation, run),
        ),
        patch("short_drama.agent.coordinator.recovery.may_decide", return_value=True),
        patch(
            "short_drama.agent.coordinator.recovery.mark_scheduled",
            side_effect=lambda *args, **kwargs: scheduled.append(True),
        ),
        patch(
            "short_drama.service.assistant.execution.waiting.collect_ready_waits", return_value=0
        ),
    ):
        count = recover(FakeFactory(), settings)

    assert count == 1
    assert scheduled == [True]
    assert run.checkpoint["lease_recovery"] == {"checkpoint_id": "cp-new", "attempts": 1}
    assert "model_connections" not in run.checkpoint
