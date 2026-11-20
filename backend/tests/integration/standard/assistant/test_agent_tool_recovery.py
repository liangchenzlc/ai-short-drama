"""Recover model-authored tool mistakes inside the real durable graph."""

import json

import pytest
from sqlalchemy import select

from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall, AgentTurn
from short_drama.domain.assistant.tasks.task import AgentOperation
from tests.integration.standard.assistant.test_agent_runtime import runtime_for
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace as harness_workspace,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import new_task
from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result

task_workspace = harness_workspace


def test_skill_argument_error_is_returned_to_model_without_aborting(task_workspace):
    factory, settings, _ = task_workspace
    _, accepted = new_task(task_workspace)
    transport = RuntimeTransport(
        [
            calls(("missing-skill-name", "runtime__load_skill", {})),
            {"text": "没有指定有效方法，已继续完成当前讨论。"},
        ],
        title_reply={"text": "错误恢复"},
    )
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        operation = session.scalar(select(AgentOperation).where(AgentOperation.run_id == run.id))
        assert operation.status == "failed"
        assert operation.error["code"] == "invalid_tool_arguments"
    result = tool_result(transport.main_requests[1], "missing-skill-name")
    assert result["error"]["code"] == "invalid_tool_arguments"
    assert "name" in result["error"]["message"]


def test_unknown_tool_is_rejected_while_valid_parallel_call_runs(task_workspace):
    factory, settings, _ = task_workspace
    _, accepted = new_task(task_workspace)
    transport = RuntimeTransport(
        [
            calls(
                ("typo", "runtime__not_a_real_tool", {}),
                ("policy", "runtime__get_generation_policy", {}),
            ),
            {"text": "已核对策略，并纠正无效工具名称。"},
        ],
        title_reply={"text": "错误恢复"},
    )
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        records = session.scalars(select(AgentToolCall).where(AgentToolCall.run_id == run.id)).all()
        assert {item.provider_call_id: item.status for item in records} == {
            "typo": "rejected",
            "policy": "succeeded",
        }
        rejected = next(item for item in records if item.provider_call_id == "typo")
        assert rejected.error["code"] == "unknown_tool"
        assert (
            session.scalar(
                select(AgentOperation.id).where(AgentOperation.tool_call_id == rejected.id)
            )
            is None
        )
    result = tool_result(transport.main_requests[1], "typo")
    assert result["error"]["code"] == "unknown_tool"
    assert "runtime__get_generation_policy" in json.dumps(result, ensure_ascii=False)
    assert not tool_result(transport.main_requests[1], "policy").get("error")


@pytest.mark.parametrize("always_truncated", [False, True])
def test_reasoning_title_grows_output_budget_and_remains_bounded(task_workspace, always_truncated):
    factory, settings, _ = task_workspace
    conversation, accepted = new_task(task_workspace)
    budgets = []

    def title(body):
        budgets.append(body.get("max_tokens", body.get("max_completion_tokens")))
        if always_truncated or budgets[-1] < 2048:
            return {"text": "", "finish_reason": "length"}
        return {"text": "镜头节奏讨论"}

    transport = RuntimeTransport([{"text": "已完成讨论。"}], title_reply=title)
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    assert budgets == ([1024, 4096, 8192] if always_truncated else [1024, 4096])
    assert len(transport.main_requests) == 1
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded" and run.usage["reserved_output_tokens"] == 0
        saved = session.get(AgentConversation, conversation.id)
        assert saved.title == ("讨论镜头节奏" if always_truncated else "镜头节奏讨论")
        turns = session.scalars(select(AgentTurn).where(AgentTurn.run_id == run.id)).all()
        assert len(turns) == len(budgets) + 1
        assert all(item.usage["settled"] for item in turns)
