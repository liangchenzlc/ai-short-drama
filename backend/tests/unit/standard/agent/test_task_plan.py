"""Plan input bounds and root-only runtime availability."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from short_drama.agent.runtime.context import RuntimeContext, execution_scope
from short_drama.agent.tools.registry import default_tool_names, get_spec


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [{"title": "步骤", "status": "pending"}] * 21,
        [{"title": "  ", "status": "pending"}],
        [{"title": "x" * 161, "status": "pending"}],
        [{"title": "步骤", "status": "in_progress"}] * 2,
        [{"title": "步骤", "status": "completed"}],
        [{"title": "步骤", "status": "pending", "id": "1"}],
    ],
)
def test_plan_rejects_unbounded_or_ambiguous_steps(steps):
    schema = get_spec("runtime__update_plan").args_schema
    with pytest.raises(ValidationError):
        schema(steps=steps)


def test_plan_trims_titles_and_accepts_all_terminal_states():
    schema = get_spec("runtime__update_plan").args_schema
    values = schema(
        steps=[
            {"title": f"  {status}  ", "status": status}
            for status in ("pending", "in_progress", "done", "failed", "skipped")
        ]
    )
    assert [step.title for step in values.steps] == [
        "pending",
        "in_progress",
        "done",
        "failed",
        "skipped",
    ]
    assert len(schema(steps=[{"title": "x" * 160, "status": "pending"}] * 20).steps) == 20


def test_plan_is_default_hidden_and_unavailable_to_child_scopes():
    spec = get_spec("runtime__update_plan")
    assert spec.is_default_for(None) and spec.is_default_for("standard")
    assert spec.hidden and not spec.child_allowed
    assert not spec.expose_mcp and spec.effect == "context"
    assert spec.name in default_tool_names(None)
    assert spec.name in default_tool_names("standard")
    context = RuntimeContext(
        owner_id=1,
        task_id=2,
        run_id=3,
        root_scope_id=4,
        factory=None,
        settings=SimpleNamespace(),
        root_tool_lookup=get_spec,
        root_tool_names=(spec.name,),
        scopes=None,
        fence=(1, "lease"),
    )
    assert context.permitted_tool_names == (spec.name,)
    token = execution_scope.set(5)
    try:
        assert context.permitted_tool_names == ()
        assert context.tool_lookup(spec.name) is None
    finally:
        execution_scope.reset(token)
