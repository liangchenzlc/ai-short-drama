"""Private artifact reads, scoped origin filtering and explicit atomic adoption."""

from sqlalchemy import func, select

from short_drama.agent.native.adoption import adopt_native_locked
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.db.scope.resource_scope import require_project
from short_drama.domain import AgentArtifact, Project
from short_drama.schemas.assistant.operations.artifacts import (
    ArtifactAdopt,
    ArtifactRead,
    ArtifactSource,
    ArtifactSummary,
)
from short_drama.schemas.base import parse_identifier
from short_drama.service.base import BaseService
from short_drama.service.creation.workspaces.access import require_workspace


class AgentArtifactService(BaseService):
    def __init__(self, session, settings=None, storage=None):
        super().__init__(session)
        self.settings, self.storage = settings, storage

    model = AgentArtifact

    def _scope(self, project_id, *, for_update=True):
        project_id = parse_identifier(project_id)
        statement = (
            select(Project)
            .where(Project.id == project_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        project = self.session.scalar(statement)
        if project is None or project.archived_at is not None:
            raise NotFound("Project does not exist")
        require_project(self.session, project_id, lock=for_update)
        return project

    def _artifact(self, creation, artifact_id, *, for_update=True):
        statement = (
            select(AgentArtifact)
            .where(
                AgentArtifact.id == parse_identifier(artifact_id),
                AgentArtifact.project_id == creation.id,
            )
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        artifact = self.session.scalar(statement)
        if artifact is None:
            raise NotFound("Artifact does not exist in this creation")
        return artifact

    def _view(self, artifact, *, detail=True):
        # An explicit allowlist protects shared reads even if private-origin records
        # are extended. No query joins messages, conversations, runs or tool calls.
        source = {
            key: value
            for key, value in artifact.source_snapshot.items()
            if key in ArtifactSource.model_fields
        }
        content = artifact.source_content
        values = {
            key: getattr(artifact, key)
            for key in ArtifactSummary.model_fields
            if key not in {"source_snapshot", "preview"}
        }
        values.update(source_snapshot=source, preview=(content or "")[:200])
        if values["apply_receipt"] is not None:
            values["apply_receipt"] = {
                key: str(value) if key.endswith("_version") and value is not None else value
                for key, value in values["apply_receipt"].items()
            }
        if not detail:
            return ArtifactSummary.model_validate(values).model_dump(mode="json")
        values.update(
            content=content,
            patch=artifact.proposed_patch,
            diff=[
                {key: item[key] for key in ("field", "before", "after")}
                for item in artifact.metadata_json.get("diff", [])
                if isinstance(item, dict) and {"field", "before", "after"} <= item.keys()
            ],
        )
        return ArtifactRead.model_validate(values).model_dump(mode="json")

    def list(
        self,
        project_id,
        offset=0,
        limit=20,
        *,
        kind=None,
        status=None,
    ):
        self.dao.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            creation = self._scope(project_id, for_update=False)
            conditions = [
                AgentArtifact.project_id == creation.id,
            ]
            if kind is not None:
                conditions.append(AgentArtifact.kind == kind)
            if status is not None:
                conditions.append(AgentArtifact.status == status)
            rows = self.session.scalars(
                select(AgentArtifact)
                .where(*conditions)
                .order_by(AgentArtifact.created_at.desc(), AgentArtifact.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
            total = self.session.scalar(
                select(func.count()).select_from(AgentArtifact).where(*conditions)
            )
            return {
                "items": [self._view(row, detail=False) for row in rows],
                "total": total,
                "offset": offset,
                "limit": limit,
            }

    def get(self, project_id, artifact_id):
        with self._transaction(read_only=True):
            creation = self._scope(project_id, for_update=False)
            return self._view(self._artifact(creation, artifact_id, for_update=False))

    def adopt(self, project_id, artifact_id, payload):
        self._payload(ArtifactAdopt, payload)
        with self._transaction():
            project = self._scope(project_id)
            artifact = self._artifact(project, artifact_id)
            if artifact.workspace_id is not None:
                require_workspace(self.session, project.id, artifact.workspace_id, writable=True)
            if artifact.kind in {
                "extraction_candidate",
                "storyboard_candidate",
                "image_candidate",
                "video_candidate",
            }:
                adopt_native_locked(
                    self.session,
                    project,
                    artifact,
                    {},
                    settings=self.settings,
                    storage=self.storage,
                )
            raise WorkflowError(
                "assistant_creation_tools_deferred",
                "创作助手候选采用本轮延期，请使用工作台保存或普通生成结果采用",
                409,
            )
