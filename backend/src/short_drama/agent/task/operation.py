"""Project an operation using the caller's trusted tool catalog."""

from short_drama.agent.runtime.trace_content import display_refs, public_tool_error
from short_drama.agent.tools.presentation import label as tool_label
from short_drama.schemas.assistant.operations.trace import ToolTraceVisibility
from short_drama.schemas.assistant.tasks.task import OperationRead


def read_operation(
    row, *, tool_lookup, undo_receipts=(), event_seq=None, result_seq=None, turn_id=None
):
    try:
        spec = tool_lookup(row.tool_name)
        visibility = spec.trace_visibility if spec is not None else ToolTraceVisibility.VISIBLE
    except KeyError:
        visibility = ToolTraceVisibility.VISIBLE
    return OperationRead(
        **(row.result or {}).get("_display", {}),
        id=row.id,
        task_id=row.task_id,
        run_id=row.run_id,
        call_id=row.tool_call_id,
        turn_id=turn_id,
        tool_name=row.tool_name,
        item_seq=row.item_seq,
        event_seq=event_seq,
        result_seq=result_seq,
        trace_visibility=visibility,
        label=tool_label(row.tool_name),
        tool_version=row.tool_version,
        plan_revision=row.plan_revision,
        state_version=row.row_version,
        phase=row.phase,
        outcome=row.status,
        result_refs=display_refs(row.result_refs),
        workbench_change=(row.result or {}).get("workbench_change"),
        skill_activations=(row.result or {}).get("skill_activations", []),
        undo_receipts=list(undo_receipts),
        error=public_tool_error(row.error),
        created_at=row.created_at,
        finished_at=row.finished_at,
    )
