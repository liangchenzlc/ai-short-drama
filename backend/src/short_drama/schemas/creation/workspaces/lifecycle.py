from datetime import UTC, datetime

from pydantic import StrictBool, field_serializer

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.projects.management.project import ProjectRead


class WorkspaceRestore(InputModel):
    project_row_version: Identifier
    active_workspace_id: Identifier


class WorkspaceCreate(WorkspaceRestore):
    settings_row_version: Identifier
    archive_current: StrictBool


class WorkspaceRead(ReadModel):
    id: Identifier
    project_id: Identifier
    sequence: int
    episodes_version: Identifier
    archived_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    created_by: Identifier | None = None
    updated_by: Identifier | None = None

    @field_serializer("archived_at", "deleted_at", "created_at", "updated_at", when_used="json")
    def utc_time(self, value: datetime | None):
        if value is None:
            return None
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return aware.isoformat().replace("+00:00", "Z")


class WorkspaceArchiveRead(WorkspaceRead):
    episode_count: int
    subject_count: int
    asset_count: int
    shot_count: int


class WorkspacePage(ReadModel):
    items: list[WorkspaceArchiveRead]
    total: int
    offset: int
    limit: int


class WorkspaceSwitchRead(ReadModel):
    project: ProjectRead
    workspace: WorkspaceRead
