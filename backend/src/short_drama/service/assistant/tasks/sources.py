from short_drama.dao.assistant.tasks.sources import WorkbenchSourceDAO
from short_drama.schemas.assistant.tasks.sources import WorkbenchTaskSource
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.common import PageResponse
from short_drama.service.assistant.tasks.base import TaskServiceBase
from short_drama.service.creation.workspaces.access import require_workspace


class WorkbenchSourceOperations(TaskServiceBase):
    def workbench_sources(self, project_id, workspace_id, offset=0, limit=20):
        self.dao.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            actor = self._actor()
            project_id, workspace_id = parse_identifier(project_id), parse_identifier(workspace_id)
            require_workspace(self.session, project_id, workspace_id)
            return PageResponse[WorkbenchTaskSource].model_validate(
                WorkbenchSourceDAO(self.session).page(
                    actor.user_id, project_id, workspace_id, offset, limit
                )
            )
