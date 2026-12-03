from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, field_serializer, field_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.text import WritingText

EpisodeTitle = Annotated[str, Field(max_length=255)]


class EpisodeValues(InputModel):
    title: Annotated[EpisodeTitle, Field(description="分集标题。")] = ""
    outline: Annotated[WritingText, Field(description="本集大纲正文。")] = ""
    script: Annotated[WritingText, Field(description="本集可编辑剧本正文。")] = ""


class EpisodeCreate(EpisodeValues):
    episodes_version: Identifier


class EpisodePatch(InputModel):
    row_version: Annotated[Identifier, Field(description="最近读取的分集 row_version。")]
    title: Annotated[EpisodeTitle | None, Field(description="新的分集标题；省略不修改。")] = None
    outline: Annotated[
        WritingText | None, Field(description="本集大纲；空字符串清空，省略不修改。")
    ] = None
    script: Annotated[
        WritingText | None, Field(description="本集剧本；空字符串清空，省略不修改。")
    ] = None
    change_source: Annotated[
        Literal["edit", "import"],
        Field(description="剧本修订来源：edit 手动或助手编辑，import 导入。"),
    ] = "edit"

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
    has_storyboard: bool = False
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
