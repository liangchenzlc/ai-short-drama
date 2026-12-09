"""Lightweight skill activation check for user-selected skills before workbench writes."""

from short_drama.core.exceptions import WorkflowError


def guard_selected_skills(session, task, run, operation, state):
    """Ensure explicitly selected skills are active in state before mutating the workbench."""
    selected = [
        item for item in (task.selected_skills or []) if isinstance(item, dict) and item.get("id")
    ]
    if not selected:
        return {}
    activations = state.get("skill_activations", [])
    active_by_id = {
        item["skill"]["id"]: item
        for item in activations
        if item.get("active") and item.get("scope_id") == str(operation.scope_id)
    }
    missing = [
        f"未加载必用 Skill：{item.get('name') or item['id']}"
        "（请先调用 runtime__load_skill 加载后再写入）"
        for item in selected
        if item["id"] not in active_by_id
    ]
    if missing:
        raise WorkflowError("standard_skill_required", "；".join(missing), 409)
    return {
        skill_id: {
            "activation_id": item["id"],
            "content_version": str(item["skill"]["content_version"]),
        }
        for skill_id, item in active_by_id.items()
    }
