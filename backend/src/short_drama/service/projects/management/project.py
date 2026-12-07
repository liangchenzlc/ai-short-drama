from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.core.identity import require_actor
from short_drama.dao.projects.management.project import ProjectDAO
from short_drama.db.access.identity import scoped_key
from short_drama.db.access.policies.project_recycle_access import accessing_archived_projects
from short_drama.db.scope.resource_scope import require_project
from short_drama.domain import Project
from short_drama.schemas import ProjectCreate, ProjectRead, ProjectUpdate
from short_drama.schemas.base import UINT64_MAX, parse_identifier
from short_drama.schemas.projects.management.creation import (
    ProjectCreateRequest,
    ProjectPatchRequest,
)
from short_drama.schemas.projects.management.project import ProjectRecycleEntry, ProjectSummary
from short_drama.service.base import BaseService, Page, utcnow
from short_drama.utils.json_digest import digest

UNTITLED_PROJECT = "未命名项目"
_UNSET = object()


class ProjectService(BaseService):
    model = Project
    create_schema = ProjectCreate
    update_schema = ProjectUpdate
    read_schema = ProjectRead

    def __init__(self, session, storage=None):
        super().__init__(session)
        self.storage = storage

    def _read(self, entity, *, canvas_summary=_UNSET, cover=_UNSET):
        dto = super()._read(entity)
        dto = dto.model_copy(update={"capabilities": {"edit": True}})
        if self.storage is not None and dto.workspace_mode == "standard":
            if cover is _UNSET:
                cover = ProjectDAO(self.session).covers([entity.id]).get(entity.id)
            if cover is not None:
                dto.cover_url = self.storage.download_url(cover.storage_locator)
        if dto.workspace_mode == "infinite_canvas":
            if canvas_summary is _UNSET:
                from short_drama.dao.canvas.document.canvas import CanvasDAO

                canvas_summary = CanvasDAO(self.session).summaries([entity.id]).get(entity.id, {})
            dto = dto.model_copy(update=canvas_summary)
        return dto

    def create_project(self, payload, *, idempotency_key=None):
        values = self._payload(ProjectCreateRequest, payload)
        with self._transaction():
            canvas_service = None
            initial_creation = {}
            if values.get("workspace_mode") == "infinite_canvas":
                from short_drama.service.canvas.document.canvas import CanvasService

                canvas_service = CanvasService(self.session)
                normalized = ProjectCreateRequest.model_validate(values).model_dump(mode="json")
                digest, receipt = canvas_service.begin_write(
                    idempotency_key, "project.create", normalized
                )
                if receipt:
                    return ProjectRead.model_validate(receipt.result_json)
            elif idempotency_key is not None:
                initial_creation, replay = self._standard_creation(values, idempotency_key)
                if replay is not None:
                    return self._read(replay)
            project, target = self.initialize_locked(values, workspace_init=initial_creation)
            result = self._read(project)
            if canvas_service:
                canvas_service.record_write(
                    key=idempotency_key,
                    operation="project.create",
                    digest=digest,
                    canvas=target,
                    result=result.model_dump(mode="json"),
                )
            return result

    def initialize_locked(self, values, *, workspace_init=None, canvas_init=None):
        """Create the project and its initial destination in the caller's transaction."""
        values = self._creation_audit(values)
        values["last_opened_at"] = values["created_at"]
        project = self.dao.create(values)
        if project.workspace_mode == "infinite_canvas":
            from short_drama.service.canvas.document.canvas import CanvasService

            return project, CanvasService(self.session).initialize_project(
                project, **(canvas_init or {})
            )
        else:
            from short_drama.service.creation.workspaces.lifecycle import WorkspaceService

            return project, WorkspaceService(self.session).initialize_locked(
                project, **(workspace_init or {})
            )

    def _standard_creation(self, values, key):
        key = key.strip()
        if not 1 <= len(key) <= 128:
            raise WorkflowError(
                "validation_error", "Idempotency-Key must contain 1 to 128 characters", 422
            )
        owner_id = require_actor(self.session).user_id
        creation_key = f"project:{scoped_key(self.session, key)}"
        request_hash = digest({"workspace_mode": "standard", **values})
        dao = ProjectDAO(self.session)
        # Serialize lookup and initialization, including a key that has no receipt yet.
        if dao.lock_creation_owner(owner_id) is None:
            raise NotFound("Account does not exist")
        receipt = dao.creation_receipt(owner_id, creation_key)
        if receipt is None:
            return {"creation_key": creation_key, "creation_hash": request_hash}, None
        if receipt.creation_hash != request_hash:
            raise WorkflowError("idempotency_conflict", "该幂等键已用于不同的新建请求", 409)
        project = dao.get(receipt.project_id)
        if project is None:
            raise NotFound("项目不存在或已删除")
        return {}, project

    def list_projects(self, offset=0, limit=20, query=""):
        with self._transaction(read_only=True):
            return self.list_projects_locked(offset, limit, query)

    def list_projects_locked(self, offset: int = 0, limit: int = 20, query: str = "") -> Page:
        rows, total = ProjectDAO(self.session).list_recent(offset, limit, query)
        from short_drama.dao.canvas.document.canvas import CanvasDAO

        summaries = CanvasDAO(self.session).summaries(
            [row.id for row in rows if row.workspace_mode == "infinite_canvas"]
        )
        covers = (
            ProjectDAO(self.session).covers(
                [row.id for row in rows if row.workspace_mode == "standard"]
            )
            if self.storage is not None
            else {}
        )
        return Page(
            items=[
                ProjectSummary(
                    **self._read(
                        row, canvas_summary=summaries.get(row.id, {}), cover=covers.get(row.id)
                    ).model_dump()
                )
                for row in rows
            ],
            total=total,
            offset=offset,
            limit=limit,
        )

    def update_project(self, identifier, payload):
        values = self._payload(ProjectPatchRequest, payload)
        version = values.pop("row_version", None)
        with self._transaction():
            entity = self._get_locked(identifier)
            if version != entity.row_version:
                raise WorkflowError(
                    "project_version_conflict",
                    "Project settings changed; reload and merge your edits",
                    409,
                )
            return self._read(self.rename_locked(entity, values["name"]))

    def rename_locked(self, project, name):
        if name != project.name:
            self._apply_update(project, {"name": name, "row_version": project.row_version + 1})
        return project

    def open(self, identifier):
        with self._transaction():
            entity = self._get_locked(identifier)
            self.dao.update(entity, {"last_opened_at": utcnow()})
            return self._read(entity)

    def list_recycled_projects(self, offset: int, limit: int) -> Page:
        require_actor(self.session)
        with self._transaction(read_only=True), accessing_archived_projects(self.session):
            rows, total = ProjectDAO(self.session).list_archived(offset, limit)
            return Page(
                items=[ProjectRecycleEntry.model_validate(row) for row in rows],
                total=total,
                offset=offset,
                limit=limit,
            )

    def restore_project(self, identifier: int | str, row_version: int | str) -> None:
        require_actor(self.session)
        project_id, expected = parse_identifier(identifier), parse_identifier(row_version)
        dao = ProjectDAO(self.session)
        with self._transaction(), accessing_archived_projects(self.session, project_id):
            entity = dao.get(project_id, for_update=True)
            if entity is None or (
                entity.workspace_mode == "infinite_canvas"
                and not dao.has_active_canvas(project_id, lock=True)
            ):
                raise NotFound("项目不在回收站中")
            if expected != entity.row_version:
                raise WorkflowError("project_version_conflict", "项目已变化，请刷新回收站", 409)
            self._set_archive_state(entity, None)

    def _set_archive_state(self, entity, archived_at):
        if entity.row_version >= UINT64_MAX:
            raise Conflict("Project version exhausted")
        self._apply_update(
            entity, {"archived_at": archived_at, "row_version": entity.row_version + 1}
        )

    def delete_project(self, identifier: int | str, row_version: int | str) -> None:
        expected = parse_identifier(row_version)
        with self._transaction():
            entity = self._get_locked(identifier)
            if entity.archived_at is not None:
                raise NotFound("项目不存在或已删除")
            if expected != entity.row_version:
                raise WorkflowError("project_version_conflict", "项目已变化，请重新核对后删除", 409)
            require_project(self.session, entity.id, owner=True)
            if entity.workspace_mode == "infinite_canvas":
                from short_drama.dao.canvas.document.canvas import CanvasDAO

                canvases = CanvasDAO(self.session).canvases(entity.id, lock=True)
                if not canvases:
                    raise WorkflowError(
                        "project_has_no_canvas", "没有可回收的画布，项目未删除", 409
                    )
                # The project hides active canvases without changing individual archive receipts.
                for canvas in canvases:
                    if canvas.row_version >= UINT64_MAX:
                        raise Conflict("Canvas version exhausted")
                    canvas.row_version += 1
            self._set_archive_state(entity, utcnow())
