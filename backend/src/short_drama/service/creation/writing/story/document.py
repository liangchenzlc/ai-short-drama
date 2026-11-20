from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.writing.story.document import StoryDocumentDAO
from short_drama.domain import StoryDocument
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.writing.story.document import (
    StoryDocumentPatch,
    StoryDocumentRead,
)
from short_drama.service.base import BaseService
from short_drama.service.creation.workspaces.access import require_workspace


class StoryDocumentService(BaseService):
    model = StoryDocument
    read_schema = StoryDocumentRead

    def __init__(self, session):
        super().__init__(session)
        self.dao = StoryDocumentDAO(session)

    def get(self, project_id, workspace_id):
        with self._transaction(read_only=True):
            return self.get_locked(project_id, workspace_id)

    def get_locked(self, project_id, workspace_id):
        return self._read(self._document(project_id, workspace_id))

    def patch(self, project_id, workspace_id, payload):
        values = self._payload(StoryDocumentPatch, payload)
        version = values.pop("row_version")
        with self._transaction(lock_request_project=False):
            document = self._document(project_id, workspace_id, writable=True)
            return self.patch_locked(document, values, row_version=version)

    def patch_locked(self, document, values, *, row_version):
        """Patch validated fields inside the caller's workspace lock and transaction."""
        if document.row_version != row_version:
            raise WorkflowError("entity_version_conflict", "故事文档已更改，请重新核对", 409)
        changes = {key: value for key, value in values.items() if getattr(document, key) != value}
        if changes:
            self._apply_update(document, changes | {"row_version": document.row_version + 1})
        return self._read(document)

    def _document(self, project_id, workspace_id, *, writable=False):
        workspace = require_workspace(
            self.session,
            parse_identifier(project_id),
            parse_identifier(workspace_id),
            writable=writable,
        )
        document = self.dao.for_workspace(workspace.id, for_update=writable)
        if document is None:
            raise NotFound("故事文档不存在")
        return document
