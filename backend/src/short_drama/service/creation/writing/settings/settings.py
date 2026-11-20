from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.writing.settings.settings import WorkspaceSettingsDAO
from short_drama.domain import WorkspaceSettings
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.writing.settings.settings import (
    WorkspaceSettingsRead,
    WorkspaceSettingsSave,
)
from short_drama.service.base import BaseService
from short_drama.service.creation.workspaces.access import require_workspace


class WorkspaceSettingsService(BaseService):
    model = WorkspaceSettings
    read_schema = WorkspaceSettingsRead

    def __init__(self, session):
        super().__init__(session)
        self.dao = WorkspaceSettingsDAO(session)

    def get(self, project_id, workspace_id):
        with self._transaction(read_only=True):
            return self.get_locked(project_id, workspace_id)

    def get_locked(self, project_id, workspace_id):
        return self._read(self._settings(project_id, workspace_id))

    def save(self, project_id, workspace_id, payload):
        values = self._payload(WorkspaceSettingsSave, payload)
        version = values.pop("row_version")
        with self._transaction(lock_request_project=False):
            settings = self._settings(project_id, workspace_id, writable=True)
            return self.save_locked(settings, values, row_version=version)

    def save_locked(self, settings, values, *, row_version):
        """Save validated fields inside the caller's workspace lock and transaction."""
        if settings.row_version != row_version:
            raise WorkflowError("entity_version_conflict", "作品设置已更改，请重新核对", 409)
        changes = {key: value for key, value in values.items() if getattr(settings, key) != value}
        if changes:
            self._apply_update(settings, changes | {"row_version": settings.row_version + 1})
        return self._read(settings)

    def _settings(self, project_id, workspace_id, *, writable=False):
        workspace = require_workspace(
            self.session,
            parse_identifier(project_id),
            parse_identifier(workspace_id),
            writable=writable,
        )
        settings = self.dao.for_workspace(workspace.id, for_update=writable)
        if settings is None:
            raise NotFound("作品设置不存在")
        return settings
