from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
from short_drama.domain import ProjectWorkspace
from short_drama.service.base import BaseService, utcnow


class WorkspaceService(BaseService):
    model = ProjectWorkspace

    def initialize_locked(self, project):
        now = utcnow()
        user_id = getattr(self.session.info.get("actor"), "user_id", None)
        audit = {"created_at": now, "updated_at": now, "created_by": user_id, "updated_by": user_id}
        dao = WorkspaceDAO(self.session)
        workspace = dao.create({"project_id": project.id, "sequence": 1, **audit})
        project.active_workspace_id = workspace.id
        self.session.flush()
        dao.create_settings(workspace.id, audit)
        dao.create_story_document(workspace.id, audit)
        return workspace
