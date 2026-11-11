from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, field_serializer

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.script.documents import WritingText


class WorkspaceSettingsValues(InputModel):
    origin: Literal["idea", "novel", "outline", "script"] | None
    source_text: WritingText
    format: Literal["single", "series"]
    planned_episode_count: Annotated[int, Field(strict=True, ge=1, le=200)] | None
    target_episode_duration_seconds: Annotated[int, Field(strict=True, ge=1, le=3600)] | None
    aspect_ratio: Literal["9:16", "16:9"] | None
    genre: Annotated[str, Field(max_length=120)]
    visual_style: Annotated[str, Field(max_length=120)]
    audience_gender: Literal["all", "female", "male"] | None
    audience_age: Literal["all", "young", "middle", "senior"] | None


class WorkspaceSettingsSave(WorkspaceSettingsValues):
    row_version: Identifier


class WorkspaceSettingsRead(WorkspaceSettingsValues, ReadModel):
    workspace_id: Identifier
    row_version: Identifier
    created_at: datetime
    updated_at: datetime
    created_by: Identifier | None
    updated_by: Identifier | None

    @field_serializer("created_at", "updated_at", when_used="json")
    def utc_time(self, value: datetime):
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return aware.isoformat().replace("+00:00", "Z")
