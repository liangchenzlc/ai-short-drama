from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.writing.settings.settings import WorkspaceSettingsDAO
from short_drama.domain import WorkspaceSettings
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.writing.settings.settings import (
    WorkspaceSettingsPatch,
    WorkspaceSettingsRead,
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
        values = self._payload(WorkspaceSettingsPatch, payload)
        version = values.pop("row_version")
        with self._transaction(lock_request_project=False):
            settings = self._settings(project_id, workspace_id, writable=True)
            return self.patch_locked(settings, values, row_version=version)

    def patch_locked(self, settings, values, *, row_version):
        if settings.row_version != row_version:
            raise WorkflowError("entity_version_conflict", "作品设置已被改动，请重新读取", 409)
        if "format" in values or "planned_episode_count" in values:
            series = values.get("format", settings.format) == "series"
            if "planned_episode_count" not in values:
                if not series:
                    values["planned_episode_count"] = 1
                elif settings.format != "series" or settings.planned_episode_count in (None, 1):
                    values["planned_episode_count"] = 24
            count = values.get("planned_episode_count", settings.planned_episode_count)
            if (series and count == 1) or (not series and count != 1):
                raise WorkflowError(
                    "invalid_episode_count", "单集固定为 1 集，多集须为 2–100 集", 422
                )
        if "origin" in values or "source_text" in values:
            origin = values.get("origin", settings.origin)
            source = values.get(
                "source_text", settings.source_text if origin == settings.origin else ""
            )
            if origin in ("novel", "script") and not source.strip():
                raise WorkflowError("missing_source_text", "请载入小说或剧本正文", 422)
        return self.apply_fields_locked(settings, values)

    def apply_fields_locked(self, settings, values):
        """Apply a checked patch or the exact fields from a verified undo receipt."""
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
