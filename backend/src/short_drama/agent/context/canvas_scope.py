"""Existing frozen scope and source rules, kept with their actual responsibility."""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from short_drama.agent.tools.contracts import CANVAS_TOOL as CANVAS_TOOL
from short_drama.domain import Project, ProjectCanvas
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.domain.canvas.document.canvas import CanvasNode


def _successful_operations(session: Session, task: AgentTask) -> list[AgentOperation]:
    return list(
        session.scalars(
            select(AgentOperation)
            .where(
                AgentOperation.task_id == task.id,
                or_(
                    and_(
                        AgentOperation.tool_name == CANVAS_TOOL,
                        AgentOperation.status == "succeeded",
                    ),
                    and_(
                        AgentOperation.tool_name == "workbench__submit_generation_batch",
                        AgentOperation.status.in_({"succeeded", "failed", "conflict"}),
                    ),
                ),
            )
            .order_by(AgentOperation.id)
        )
    )


def canvas_result_keys(session: Session, owner: int, task: AgentTask) -> set[str]:
    created = {
        (
            str((operation.result or {})["project_id"]),
            (operation.result or {})["canvas_id"],
            change["id"],
        )
        for operation in _successful_operations(session, task)
        for change in operation.changes
        if change["kind"] == "canvas_node" and change["before"] is None
    }
    if not created:
        return set()
    rows = session.execute(
        select(CanvasNode.node_key, ProjectCanvas.source_key, Project.id)
        .join(ProjectCanvas, ProjectCanvas.id == CanvasNode.canvas_id)
        .join(Project, Project.id == ProjectCanvas.project_id)
        .where(
            CanvasNode.node_key.in_({key for _project, _canvas, key in created}),
            CanvasNode.archived_at.is_(None),
            ProjectCanvas.archived_at.is_(None),
            Project.archived_at.is_(None),
            Project.workspace_mode == "infinite_canvas",
            Project.owner_user_id == owner,
        )
    ).all()
    return {
        f"{project}:{canvas}:node:{key}"
        for key, canvas, project in rows
        if (str(project), canvas, key) in created
    }
