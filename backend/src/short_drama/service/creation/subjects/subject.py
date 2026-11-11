import hashlib
import json

from pydantic import TypeAdapter, ValidationError

from short_drama.core.exceptions import BusinessError, Conflict, NotFound, WorkflowError
from short_drama.dao.creation.subjects.subject import SubjectDAO
from short_drama.db.access.identity import scoped_key
from short_drama.domain import Project, Subject
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.subjects.subject import (
    PROFILE_MODELS,
    SubjectCreate,
    SubjectKind,
    SubjectPage,
    SubjectPatch,
    SubjectRead,
    SubjectUsage,
    name_key,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.subjects.rename import SubjectRenameService
from short_drama.service.creation.workspaces.access import require_workspace


class SubjectService(BaseService):
    model = Subject
    read_schema = SubjectRead

    def __init__(self, session):
        super().__init__(session)
        self.dao = SubjectDAO(session)

    def list(self, project_id, workspace_id, offset=0, limit=20, *, kind=None, archived=False):
        self.dao.validate_pagination(offset, limit)
        if kind is not None:
            kind = TypeAdapter(SubjectKind).validate_python(kind)
        archived = TypeAdapter(bool).validate_python(archived)
        with self._transaction(read_only=True):
            workspace = self._workspace(project_id, workspace_id)
            return SubjectPage(
                items=[
                    self._read(subject)
                    for subject in self.dao.list_for_workspace(
                        workspace.id, kind, archived, offset, limit
                    )
                ],
                total=self.dao.count_for_workspace(workspace.id, kind, archived),
                offset=offset,
                limit=limit,
            )

    def get(self, project_id, workspace_id, subject_id):
        with self._transaction(read_only=True):
            workspace = self._workspace(project_id, workspace_id)
            return self._read(self._subject(workspace.id, subject_id))

    def create(self, project_id, workspace_id, payload, *, idempotency_key):
        values = {"summary": "", "description": "", "profile": {}} | self._payload(
            SubjectCreate, payload
        )
        project_id, workspace_id = parse_identifier(project_id), parse_identifier(workspace_id)
        key, digest = self._creation_intent(project_id, workspace_id, values, idempotency_key)
        try:
            with self._transaction():
                workspace = self._workspace(project_id, workspace_id, writable=True)
                existing = self.dao.creation(key)
                if existing is not None:
                    return self._replay(workspace.id, existing, digest), False
                normalized = self._available_name(workspace.id, values["kind"], values["name"])
                subject = self.dao.create(
                    self._creation_audit(
                        values
                        | {
                            "workspace_id": workspace.id,
                            "name_key": normalized,
                            "row_version": 1,
                            "creation_key": key,
                            "creation_hash": digest,
                        }
                    )
                )
                return self._read(subject), True
        except Conflict:
            # Scoped creation keys remain globally unique across separate project locks.
            with self._transaction():
                workspace = self._workspace(project_id, workspace_id, writable=True)
                existing = self.dao.creation(key)
                if existing is None:
                    raise
                return self._replay(workspace.id, existing, digest), False

    def patch(self, project_id, workspace_id, subject_id, payload):
        values = self._payload(SubjectPatch, payload)
        version = values.pop("row_version")
        rename_mode = values.pop("rename_mode", "keep_text")
        with self._transaction():
            self._require(Project, project_id)
            workspace = self._workspace(project_id, workspace_id)
            self._subject(workspace.id, subject_id, with_text=False)
            self._workspace(project_id, workspace_id, writable=True)
            subject = self._subject(workspace.id, subject_id, for_update=True)
            if subject.row_version != version:
                raise WorkflowError("entity_version_conflict", "主体资料已更改，请重新核对", 409)
            if "profile" in values:
                values["profile"] = self._profile(subject.kind, values["profile"])
            if "name" in values:
                values["name_key"] = self._available_name(
                    workspace.id, subject.kind, values["name"], subject.id
                )
            if "archived" in values:
                archived = values.pop("archived")
                values["archived_at"] = (subject.archived_at or utcnow()) if archived else None
            changes = {
                name: value for name, value in values.items() if getattr(subject, name) != value
            }
            if "name" in changes and rename_mode == "replace_script_mentions":
                SubjectRenameService(self.session).replace_locked(
                    workspace.id, subject.name, changes["name"]
                )
            if changes:
                self._apply_update(subject, changes | {"row_version": subject.row_version + 1})
            return self._read(subject)

    def usage(self, project_id, workspace_id, subject_id):
        with self._transaction(read_only=True):
            workspace = self._workspace(project_id, workspace_id)
            subject = self._subject(workspace.id, subject_id, with_text=False)
            return SubjectUsage(
                # Asset binding is introduced in Task 07; legacy asset names are unrelated.
                bound_asset_count=0,
                script_match_episode_count=self.dao.script_match_episode_count(
                    workspace.id, subject.name
                ),
            )

    def _workspace(self, project_id, workspace_id, *, writable=False):
        return require_workspace(
            self.session,
            parse_identifier(project_id),
            parse_identifier(workspace_id),
            writable=writable,
        )

    def _subject(self, workspace_id, subject_id, *, for_update=False, with_text=True):
        subject = self.dao.for_workspace(
            workspace_id, parse_identifier(subject_id), for_update=for_update, with_text=with_text
        )
        if subject is None:
            raise NotFound("主体不存在或不属于此工作台")
        return subject

    def _available_name(self, workspace_id, kind, name, subject_id=None):
        key = name_key(name)
        existing = self.dao.for_name(workspace_id, kind, key, exclude_id=subject_id)
        if existing is not None:
            raise WorkflowError(
                "subject_name_conflict",
                "此类型已存在同名主体",
                409,
                {"existing_subject_id": existing.id, "archived": existing.archived_at is not None},
            )
        return key

    @staticmethod
    def _profile(kind, values):
        try:
            return PROFILE_MODELS[kind].model_validate(values).model_dump(exclude_unset=True)
        except ValidationError:
            raise WorkflowError("validation_error", "主体资料字段与类型不符", 422) from None

    def _read(self, entity):
        return SubjectRead(
            **{
                name: getattr(entity, name)
                for name in SubjectRead.model_fields
                if name != "archived"
            },
            archived=entity.archived_at is not None,
        )

    def _replay(self, workspace_id, existing, digest):
        if existing["workspace_id"] != workspace_id or existing["creation_hash"] != digest:
            raise WorkflowError("idempotency_conflict", "该幂等键已用于不同的新建请求")
        return self._read(self._subject(workspace_id, existing["id"]))

    def _creation_intent(self, project_id, workspace_id, values, raw_key):
        key = raw_key.strip() if isinstance(raw_key, str) else ""
        if not 1 <= len(key) <= 128:
            raise WorkflowError(
                "validation_error", "Idempotency-Key must contain 1 to 128 characters", 422
            )
        content = json.dumps(
            {
                "kind": "subject",
                "project_id": project_id,
                "workspace_id": workspace_id,
                "payload": values,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return scoped_key(self.session, key), hashlib.sha256(content).hexdigest()

    def _before_delete(self, entity):
        raise BusinessError("主体仅支持归档或恢复")
