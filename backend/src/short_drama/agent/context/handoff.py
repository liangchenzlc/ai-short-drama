"""Compact cross-run task handoff when continuing or recovering a task."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.agent.context.delegation_results import inherited_business_outputs_locked
from short_drama.domain.assistant.execution.models import AgentRun

MAX_COMMITTED_OUTPUTS = 12


def _output_summary(operation) -> dict:
    return {
        "operation_id": str(operation.id),
        "tool_name": operation.tool_name,
        "result_refs": operation.result_refs or [],
    }


def build_task_handoff_locked(
    session: Session,
    task,
    run: AgentRun,
    scope_id: int,
) -> dict | None:
    if not (run.checkpoint or {}).get("resume_history"):
        return None
    previous = session.scalar(
        select(AgentRun)
        .where(AgentRun.task_id == task.id, AgentRun.id < run.id)
        .order_by(AgentRun.id.desc())
        .limit(1)
    )
    inherited = inherited_business_outputs_locked(session, run, scope_id)
    handoff = {
        "sandbox_note": (
            "上一轮的临时沙盒文件已清理；未落库的中间草稿请先从工作区重新读取再续写，"
            "已落库成果见 committed_outputs。"
        ),
        "committed_outputs": [_output_summary(item) for item in inherited[-MAX_COMMITTED_OUTPUTS:]],
        "omitted_outputs": max(0, len(inherited) - MAX_COMMITTED_OUTPUTS),
    }
    if previous is not None:
        handoff["previous_run"] = {
            "run_id": str(previous.id),
            "status": previous.status,
            "error_code": (previous.error or {}).get("code"),
        }
    if task.plan.get("steps"):
        handoff["plan_steps"] = task.plan["steps"]
    return handoff
