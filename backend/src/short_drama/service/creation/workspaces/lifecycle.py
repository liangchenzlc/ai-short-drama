import hashlib
import json
from datetime import datetime

from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
from short_drama.dao.creation.writing.settings.settings import WorkspaceSettingsDAO
from short_drama.dao.projects.management.project import ProjectDAO
from short_drama.db.access.identity import scoped_key
from short_drama.domain import ProjectWorkspace
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.workspaces.lifecycle import (
    WorkspaceArchiveRead,
    WorkspaceCreate,
    WorkspacePage,
    WorkspaceRead,
    WorkspaceRestore,
    WorkspaceSwitchRead,
)
from short_drama.schemas.creation.writing.settings.settings import WorkspaceSettingsValues
from short_drama.schemas.projects.management.project import ProjectRead
from short_drama.service.base import BaseService, utcnow


class WorkspaceService(BaseService):
    model = ProjectWorkspace

    def __init__(self, session):
        super().__init__(session)
        self.dao = WorkspaceDAO(session)

    def initialize_locked(self, project, *, creation_key=None, creation_hash=None, settings=None):
        now = utcnow()
        user_id = getattr(self.session.info.get("actor"), "user_id", None)
        audit = {"created_at": now, "updated_at": now, "created_by": user_id, "updated_by": user_id}
        dao = WorkspaceDAO(self.session)
        workspace = dao.create(
            {
                "project_id": project.id,
                "sequence": 1,
                "creation_key": creation_key,
                "creation_hash": creation_hash,
                **audit,
            }
        )
        project.active_workspace_id = workspace.id
        self.session.flush()
        dao.create_settings(
            workspace.id,
            audit,
            settings
            if settings is not None
            else {
                "planned_episode_count": 1,
                "aspect_ratio": "9:16",
                "visual_style": "",
            },
        )
        dao.create_story_document(workspace.id, audit)
        self._initialize_sound_mode(workspace)
        return workspace

    def _initialize_sound_mode(self, workspace):
        from short_drama.core.config import Settings

        settings = Settings()
        if settings.native_video_enabled and settings.audio_production_enabled:
            self.dao.create_sound_mode(workspace)

    def list_archives(self, project_id, offset=0, limit=20):
        self.dao.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            project = self._project(project_id, for_update=False)
            rows = self.dao.archives(project, offset, limit)
            counts = self.dao.content_counts([row.id for row in rows])
            return WorkspacePage(
                items=[
                    WorkspaceArchiveRead(
                        **WorkspaceRead.model_validate(row).model_dump(), **counts[row.id]
                    )
                    for row in rows
                ],
                total=self.dao.archive_count(project),
                offset=offset,
                limit=limit,
            )

    def create_workspace(self, project_id, payload, *, idempotency_key):
        values = self._payload(WorkspaceCreate, payload)
        project_id = parse_identifier(project_id)
        key, digest = self._creation_intent(project_id, values, idempotency_key)
        try:
            with self._transaction():
                project = self._project(project_id)
                existing = self.dao.creation(key)
                if existing is not None:
                    return self._replay(project, existing, digest), False
                self._require_switch(project, values)
                current = self._workspace(project.id, project.active_workspace_id)
                settings = WorkspaceSettingsDAO(self.session).for_workspace(
                    current.id, for_update=True
                )
                if settings.row_version != values["settings_row_version"]:
                    raise WorkflowError(
                        "entity_version_conflict", "作品设置已更改，请重新核对", 409
                    )
                copied = {
                    name: getattr(settings, name) for name in WorkspaceSettingsValues.model_fields
                }
                self._apply_update(
                    current,
                    {
                        "archived_at": utcnow() if values["archive_current"] else None,
                        "deleted_at": None if values["archive_current"] else utcnow(),
                    },
                )
                workspace = self.dao.create(
                    self._creation_audit(
                        {
                            "project_id": project.id,
                            "sequence": self.dao.next_sequence(project.id),
                            "creation_key": key,
                            "creation_hash": digest,
                        }
                    )
                )
                self._switch_project(project, workspace.id)
                audit = {
                    name: getattr(workspace, name)
                    for name in ("created_at", "updated_at", "created_by", "updated_by")
                }
                self.dao.create_settings(workspace.id, audit, copied)
                self.dao.create_story_document(workspace.id, audit)
                self._initialize_sound_mode(workspace)
                return self._result(project, workspace), True
        except Conflict:
            # The scoped key is shared across project locks.
            with self._transaction():
                project = self._project(project_id)
                existing = self.dao.creation(key)
                if existing is None:
                    raise
                return self._replay(project, existing, digest), False

    def restore(self, project_id, workspace_id, payload):
        values = self._payload(WorkspaceRestore, payload)
        with self._transaction():
            project = self._project(project_id)
            target = self._workspace(project.id, workspace_id)
            self._require_switch(project, values)
            if target.id == project.active_workspace_id:
                raise WorkflowError("workspace_already_current", "此工作台已是当前工作台", 409)
            if target.archived_at is None:
                raise WorkflowError("workspace_not_archived", "此工作台不处于归档状态", 409)
            current = self._workspace(project.id, project.active_workspace_id)
            self._apply_update(current, {"archived_at": utcnow()})
            self._apply_update(target, {"archived_at": None})
            self._switch_project(project, target.id)
            return self._result(project, target)

    def _project(self, project_id, *, for_update=True):
        project = self.dao.project(parse_identifier(project_id), for_update=for_update)
        if project is None:
            raise NotFound("项目不存在或无权访问")
        return project

    def _workspace(self, project_id, workspace_id):
        workspace = self.dao.for_project(
            project_id, parse_identifier(workspace_id), for_update=True
        )
        if workspace is None:
            raise NotFound("工作台不存在或已丢弃")
        return workspace

    @staticmethod
    def _require_switch(project, values):
        if project.row_version != values["project_row_version"]:
            raise WorkflowError("project_version_conflict", "项目已更改，请重新核对", 409)
        if project.active_workspace_id != values["active_workspace_id"]:
            raise WorkflowError("workspace_version_conflict", "当前工作台已切换，请重新核对", 409)

    def _switch_project(self, project, workspace_id):
        ProjectDAO(self.session).update(
            project,
            {
                "active_workspace_id": workspace_id,
                "row_version": project.row_version + 1,
                "updated_at": max(utcnow(), project.created_at or datetime.min),
                "updated_by": getattr(self.session.info.get("actor"), "user_id", None),
            },
        )

    def _result(self, project, workspace):
        return WorkspaceSwitchRead(
            project=ProjectRead.model_validate(project).model_copy(
                update={"capabilities": {"edit": True}}
            ),
            workspace=WorkspaceRead.model_validate(workspace),
        )

    def _replay(self, project, existing, digest):
        if existing["project_id"] != project.id or existing["creation_hash"] != digest:
            raise WorkflowError("idempotency_conflict", "该幂等键已用于不同的新建请求", 409)
        if existing["deleted_at"] is not None:
            raise NotFound("工作台不存在或已丢弃")
        return self._result(project, self._workspace(project.id, existing["id"]))

    def _creation_intent(self, project_id, values, raw_key):
        key = raw_key.strip() if isinstance(raw_key, str) else ""
        if not 1 <= len(key) <= 128:
            raise WorkflowError(
                "validation_error", "Idempotency-Key must contain 1 to 128 characters", 422
            )
        content = json.dumps(
            {"kind": "workspace", "project_id": project_id, "payload": values},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return scoped_key(self.session, key), hashlib.sha256(content).hexdigest()
