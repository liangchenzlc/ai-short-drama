from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, field_serializer, field_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.text import WritingText

DramaOrigin = Literal["idea", "novel", "script"]
DramaStyle = Literal["写实电影", "日系赛璐璐", "国风水墨", "3D 动画", "美式卡通", "Q 版", ""]
EpisodeCount = Annotated[int, Field(strict=True, ge=1, le=100)]


class WorkspaceSettingsValues(InputModel):
    origin: Annotated[
        Literal["idea", "novel", "outline", "script"] | None,
        Field(description="故事来源类型；null 表示未设置。"),
    ]
    source_text: Annotated[WritingText, Field(description="来源文本或创作想法。")]
    format: Annotated[
        Literal["single", "series"], Field(description="剧集：single 单集，series 多集。")
    ]
    planned_episode_count: Annotated[
        Annotated[int, Field(strict=True, ge=1, le=200)] | None,
        Field(description="计划集数；null 表示未确定。"),
    ]
    target_episode_duration_seconds: Annotated[
        Annotated[int, Field(strict=True, ge=1, le=3600)] | None,
        Field(description="每集目标时长，单位秒；null 表示未确定。"),
    ]
    aspect_ratio: Annotated[
        Literal["9:16", "16:9"] | None, Field(description="目标画幅；null 表示未设置。")
    ]
    genre: Annotated[Annotated[str, Field(max_length=120)], Field(description="题材。")]
    visual_style: Annotated[Annotated[str, Field(max_length=120)], Field(description="视觉风格。")]
    audience_gender: Annotated[
        Literal["all", "female", "male"] | None,
        Field(description="目标受众性别；null 表示未设置。"),
    ]
    audience_age: Annotated[
        Literal["all", "young", "middle", "senior"] | None,
        Field(description="目标受众年龄；null 表示未设置。"),
    ]


class WorkspaceSettingsPatch(InputModel):
    origin: DramaOrigin | None = None
    source_text: WritingText | None = None
    format: Literal["single", "series"] | None = None
    planned_episode_count: EpisodeCount | None = None
    aspect_ratio: Literal["9:16", "16:9"] | None = None
    visual_style: DramaStyle | None = None

    row_version: Annotated[Identifier, Field(description="最近读取的工作台设定 row_version。")]

    @field_validator(
        "origin", "source_text", "format", "planned_episode_count", "aspect_ratio", "visual_style"
    )
    @classmethod
    def omitted_not_null(cls, value):
        if value is None:
            raise ValueError("未修改的字段请省略；无风格使用空字符串")
        return value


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
