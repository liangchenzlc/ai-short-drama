from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO


def require_workspace(session, project_id, workspace_id, *, writable=False):
    dao = WorkspaceDAO(session)
    project = dao.project(project_id, for_update=writable)
    if project is None:
        raise NotFound("项目不存在或无权访问")
    workspace = dao.for_project(project.id, workspace_id, for_update=writable)
    if workspace is None:
        raise NotFound("工作台不存在或已丢弃")
    if writable and (
        workspace.archived_at is not None or project.active_workspace_id != workspace.id
    ):
        raise WorkflowError("workspace_archived", "此工作台已归档，内容只读", 409)
    return workspace
