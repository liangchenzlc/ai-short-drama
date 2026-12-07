"""Lightweight skill delivery check for user-selected skills before workbench writes."""

from short_drama.agent.skill.delivery import required_skills, skill_delivery
from short_drama.core.exceptions import WorkflowError
from short_drama.domain.assistant.execution.models import AgentToolCall, AgentTurn


def guard_selected_skills(session, task, run, operation, state):
    """Ensure explicitly selected skills are active before mutating the workbench."""
    required, issues = required_skills(run, task.selected_skills, [])
    activations = state.get("skill_activations", [])
    observed = {
        item["skill"]["id"]: item["skill"]
        for item in activations
        if item.get("active") and item.get("scope_id") == str(operation.scope_id)
    }
    if not (observed or required or issues):
        return {}
    call = session.get(AgentToolCall, operation.tool_call_id)
    turn = session.get(AgentTurn, call.turn_id)
    proofs = skill_delivery(turn, run, operation.scope_id, observed | required, activations)
    issues.extend(
        f"未在本步请求送达必用 Skill：{required[key]['name']}"
        "（请先调用 runtime__load_skill 加载该版本后再写入）"
        for key in required.keys() - proofs.keys()
    )
    if issues:
        raise WorkflowError("standard_skill_required", "；".join(issues), 409)
    return proofs
