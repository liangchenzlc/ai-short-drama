from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, field_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.drafts.drafts import GenerationSettingsSummary
from short_drama.schemas.creation.storyboard.management.script import (
    ShotDetails,
    ShotSizeEnum,
    ShotTitle,
)


def shot_script_text(value: str) -> str:
    if len(value.encode("utf-8")) > 1024 * 1024:
        raise ValueError("shot script exceeds 1 MiB UTF-8")
    return value


ShotScriptText = Annotated[str, AfterValidator(shot_script_text)]
ShotSourceExcerpt = Annotated[
    str, Field(max_length=8000, description="对应剧本的连续原文；无来源时留空。")
]


class StoryboardValues(InputModel):
    title: Annotated[ShotTitle, Field(description="分镜标题；省略使用未命名分镜。")] = "未命名分镜"
    shot_size: Annotated[ShotSizeEnum | None, Field(description="镜头景别；null 表示未设置。")] = (
        None
    )
    script: Annotated[ShotScriptText, Field(description="分镜镜头正文。")] = ""
    source_excerpt: ShotSourceExcerpt = ""
    details: Annotated[ShotDetails, Field(description="原生机位与运镜字段。")] = Field(
        default_factory=dict
    )
    duration_ms: Annotated[int, Field(description="镜头建议时长，单位毫秒；必须为整秒。")] = Field(
        default=3000, strict=True, ge=1000, le=3600000, multiple_of=1000
    )
    asset_ids: list[Identifier] = Field(default_factory=list, max_length=100)

    @field_validator("asset_ids")
    @classmethod
    def unique_assets(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("asset_ids must not contain duplicates")
        return value


class StoryboardCreate(StoryboardValues):
    shots_version: Identifier


class StoryboardUpdate(InputModel):
    row_version: Identifier = Field(description="目标镜头当前 row_version；来自最近一次分镜读取。")
    title: ShotTitle = Field(default=None, description="分场/镜头标题；省略表示不修改。")
    shot_size: ShotSizeEnum | None = Field(
        default=None, description="镜头景别枚举；显式 null 可清除景别。"
    )
    script: ShotScriptText = Field(
        default=None, description="分镜镜头/分场正文；不是 ProjectScript 整篇剧本。"
    )
    source_excerpt: ShotSourceExcerpt = None
    details: ShotDetails = Field(default=None, description="机位与运镜。")
    duration_ms: int = Field(
        default=None,
        strict=True,
        ge=1000,
        le=3600000,
        multiple_of=1000,
        description="镜头建议时长，单位毫秒。",
    )

    @field_validator(
        "title",
        "script",
        "source_excerpt",
        "details",
        "duration_ms",
    )
    @classmethod
    def require_value(cls, value):
        if value is None:
            raise ValueError("field cannot be null")
        return value


class StoryboardOrder(InputModel):
    shots_version: Identifier
    shot_ids: list[Identifier] = Field(max_length=500)

    @field_validator("shot_ids")
    @classmethod
    def unique_shots(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("shot_ids must not contain duplicates")
        return value


class StoryboardGeneratedShot(InputModel):
    title: ShotTitle = ""
    shot_size: ShotSizeEnum | None = None
    details: ShotDetails = Field(default_factory=dict)
    source_excerpt: ShotSourceExcerpt = ""
    story_beat: Annotated[str, Field(max_length=8000)] = ""
    script: ShotScriptText
    duration_ms: int = Field(default=3000, strict=True, ge=1000, le=3600000, multiple_of=1000)
    asset_ids: list[Identifier] = Field(default_factory=list, max_length=100)

    @field_validator("asset_ids")
    @classmethod
    def generated_unique_assets(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("asset_ids must not contain duplicates")
        return value


class StoryboardResultAsset(ReadModel):
    id: Identifier
    kind: Literal["character", "prop", "scene"] | None
    name: str
    available: bool
    snapshot_missing: bool


class StoryboardResultShot(ReadModel):
    position: int = Field(ge=1)
    title: str
    shot_size: ShotSizeEnum | None = None
    details: ShotDetails = Field(default_factory=dict)
    script: str
    duration_ms: int = Field(ge=1000, le=3600000)
    source_excerpt: str
    story_beat: str
    asset_ids: list[Identifier]
    assets: list[StoryboardResultAsset]


class StoryboardResultAdoption(ReadModel):
    mode: Literal["append", "replace"]
    shot_ids: list[Identifier] = Field(default_factory=list)
    applied_at: datetime | None = None
    workspace_id: Identifier | None = None
    episode_id: Identifier | None = None
    before_shots_version: Identifier | None = None
    after_shots_version: Identifier | None = None


class StoryboardResultPage(ReadModel):
    generation_id: Identifier
    items: list[StoryboardResultShot]
    total: int = Field(ge=0)
    total_duration_ms: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    applied: StoryboardResultAdoption | None


class ShotImageRead(ReadModel):
    media_id: Identifier
    media_asset_id: Identifier | None = None
    url: str | None = None
    width: int | None = None
    height: int | None = None
    layout: Literal["single", "four", "five", "nine"] | None
    aspect: Literal["16:9", "9:16", "1:1", "4:3", "3:4"] | None = None
    resolution: str | None
    is_stale: bool


class ShotVideoRead(ReadModel):
    id: Identifier
    media_id: Identifier
    media_asset_id: Identifier | None = None
    url: str | None = None
    resolution: str | None
    duration_ms: int | None
    is_stale: bool
    first_frame_media_id: Identifier | None = None


class ShotRead(ReadModel):
    generation_settings: GenerationSettingsSummary | None = None
    video_generation_settings: GenerationSettingsSummary | None = None
    id: Identifier
    project_id: Identifier
    workspace_id: Identifier
    episode_id: Identifier
    position: int
    title: ShotTitle = ""
    shot_size: ShotSizeEnum | None = None
    script: str
    details: ShotDetails = Field(default_factory=dict)
    duration_ms: int
    source_excerpt: str
    row_version: Identifier
    asset_ids: list[Identifier]
    context_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    image: ShotImageRead | None
    has_image: bool
    has_video: bool
    video_system_prompt: str = ""
    video_context_hash: str = ""
    native_speech: dict | None = None
    video: ShotVideoRead | None = None
    deleted_at: datetime | None


class ShotMutationRead(ReadModel):
    shot: ShotRead
    shots_version: Identifier


class ShotPage(ReadModel):
    project_id: Identifier
    workspace_id: Identifier
    episode_id: Identifier
    shots_version: Identifier
    items: list[ShotRead]
    total: int
    offset: int
    limit: int


class ShotOrderRead(ReadModel):
    shots_version: Identifier
    ordered_ids: list[Identifier]
