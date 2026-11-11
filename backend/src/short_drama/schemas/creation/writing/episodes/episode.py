from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, field_serializer, field_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.script.documents import WritingText

EpisodeTitle = Annotated[str, Field(max_length=255)]


class EpisodeCreate(InputModel):
    episodes_version: Identifier
    title: EpisodeTitle = ""
    outline: WritingText = ""
    script: WritingText = ""


class EpisodePatch(InputModel):
    row_version: Identifier
    title: EpisodeTitle | None = None
    outline: WritingText | None = None
    script: WritingText | None = None
    change_source: Literal["edit", "import"] = "edit"

    @field_validator("title", "outline", "script")
    @classmethod
    def require_text(cls, value):
        if value is None:
            raise ValueError("text must be a string; use an empty string to clear it")
        return value


class EpisodeReorder(InputModel):
    episodes_version: Identifier
    episode_ids: list[Identifier]


class EpisodeSummary(ReadModel):
    id: Identifier
    position: int
    title: str
    outline_excerpt: str
    has_outline: bool
    has_script: bool
    row_version: Identifier
    shots_version: Identifier


class EpisodeRead(ReadModel):
    id: Identifier
    workspace_id: Identifier
    position: int
    title: str
    outline: str
    script: str
    row_version: Identifier
    shots_version: Identifier
    created_at: datetime
    updated_at: datetime
    created_by: Identifier | None
    updated_by: Identifier | None

    @field_serializer("created_at", "updated_at", when_used="json")
    def utc_time(self, value: datetime):
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return aware.isoformat().replace("+00:00", "Z")


class EpisodePage(ReadModel):
    items: list[EpisodeSummary]
    total: int
    offset: int
    limit: int
    episodes_version: Identifier


class EpisodeMutationRead(ReadModel):
    episode: EpisodeRead
    episodes_version: Identifier
