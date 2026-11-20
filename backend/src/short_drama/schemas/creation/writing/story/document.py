from datetime import UTC, datetime
from typing import Annotated

from pydantic import Field, field_serializer, field_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.text import WritingText


class StoryDocumentPatch(InputModel):
    row_version: Annotated[Identifier, Field(description="最近读取的故事文档 row_version。")]
    logline: Annotated[
        Annotated[str, Field(max_length=2000)] | None,
        Field(description="一句话故事；空字符串清空，省略不修改。"),
    ] = None
    synopsis: Annotated[
        WritingText | None, Field(description="故事梗概；空字符串清空，省略不修改。")
    ] = None
    world_background: Annotated[
        WritingText | None, Field(description="世界观正文；空字符串清空，省略不修改。")
    ] = None
    global_outline: Annotated[
        WritingText | None, Field(description="全局大纲正文；空字符串清空，省略不修改。")
    ] = None

    @field_validator("logline", "synopsis", "world_background", "global_outline")
    @classmethod
    def require_text(cls, value):
        if value is None:
            raise ValueError("text must be a string; use an empty string to clear it")
        return value


class StoryDocumentRead(ReadModel):
    workspace_id: Identifier
    logline: str
    synopsis: str
    world_background: str
    global_outline: str
    row_version: Identifier
    created_at: datetime
    updated_at: datetime
    created_by: Identifier | None
    updated_by: Identifier | None

    @field_serializer("created_at", "updated_at", when_used="json")
    def utc_time(self, value: datetime):
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return aware.isoformat().replace("+00:00", "Z")
