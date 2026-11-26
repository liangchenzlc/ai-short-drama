"""按本人、工作台、稳定对象和用途隔离的生成草稿合同。"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import Field, field_serializer, field_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.generations.admission.generation import Aspect

DraftPurpose = Literal["asset_image", "storyboard_image", "storyboard_video"]


def draft_prompt_limit(purpose: DraftPurpose) -> int:
    return 16000 if purpose == "storyboard_video" else 4000


class DraftImageSettings(InputModel):
    aspect: Annotated[Aspect | None, Field(description="图片画幅；null 使用原生默认值。")] = None
    resolution: Annotated[
        Literal["1K", "2K", "4K"] | None, Field(description="图片分辨率；null 使用原生默认值。")
    ] = None
    count: Annotated[int, Field(description="生成图片张数，支持 1、2、4。")] = Field(
        default=1, strict=True, ge=1, le=4
    )
    layout: Annotated[
        Literal["single", "four", "five", "nine"],
        Field(description="分镜图片布局；single 为单图，其他为多格布局。"),
    ] = "single"

    @field_validator("count")
    @classmethod
    def supported_count(cls, value):
        if value not in (1, 2, 4):
            raise ValueError("图片张数仅支持 1、2、4")
        return value


class DraftVideoSettings(InputModel):
    aspect: Annotated[Aspect | None, Field(description="视频画幅；null 使用原生默认值。")] = None
    resolution: Annotated[
        Literal["480p", "720p", "1080p"] | None,
        Field(description="视频分辨率；null 使用原生默认值。"),
    ] = None
    duration_ms: Annotated[
        int | None, Field(description="视频时长，单位毫秒；非空时必须为整秒。")
    ] = Field(default=None, strict=True, ge=1000, le=3600000, multiple_of=1000)


class DraftVideoAssetReference(InputModel):
    type: Annotated[Literal["asset"], Field(description="视频素材参考；固定为 asset。")]
    asset_id: Annotated[Identifier, Field(description="参考素材的真实 ID。")]


class DraftVideoShotImageReference(InputModel):
    type: Annotated[
        Literal["shot_image"], Field(description="视频分镜图片参考；固定为 shot_image。")
    ]
    media_id: Annotated[Identifier, Field(description="参考分镜图片的真实媒体 ID。")]


DraftVideoReference = Annotated[
    DraftVideoAssetReference | DraftVideoShotImageReference, Field(discriminator="type")
]


class DraftContent(InputModel):
    model_config_id: Annotated[
        Identifier | None, Field(description="本人生成模型配置 ID；null 清除模型选择。")
    ] = None
    input_text: Annotated[
        Annotated[str, Field(max_length=16000)],
        Field(description="生成提示词；空字符串清空已有提示词。"),
    ] = ""
    image_settings: Annotated[
        DraftImageSettings | None, Field(description="原生图片参数；图片生成用途使用此字段。")
    ] = None
    video_settings: Annotated[
        DraftVideoSettings | None, Field(description="原生视频参数；图片生成用途不使用此字段。")
    ] = None
    reference_media_ids: Annotated[
        list[Identifier], Field(description="图片生成参考媒体的真实 ID 列表；空列表清空引用。")
    ] = Field(default_factory=list, max_length=16)
    video_references: Annotated[
        list[DraftVideoReference], Field(description="原生视频参考列表；图片生成用途不使用此字段。")
    ] = Field(default_factory=list, max_length=100)


class UserCreationDraftSave(DraftContent):
    row_version: Annotated[
        Identifier | None,
        Field(description="本人设置的写入版本；已有记录必须匹配，首次保存使用 null 或省略。"),
    ] = None


class GenerationSettingsSummary(ReadModel):
    prompt_summary: str
    row_version: Identifier
    settings_version: Identifier


class UserCreationDraftCreate(DraftContent):
    object_id: Identifier
    purpose: DraftPurpose


class DraftReferenceImage(ReadModel):
    media_id: Identifier
    name: str | None = None
    url: str | None = None
    width: int | None = None
    height: int | None = None


class UserCreationDraftRead(ReadModel):
    id: Identifier
    user_id: Identifier
    project_id: Identifier
    workspace_id: Identifier
    object_id: Identifier
    purpose: DraftPurpose
    model_config_id: Identifier | None
    input_text: str
    image_settings: DraftImageSettings | None
    video_settings: DraftVideoSettings | None
    reference_media_ids: list[Identifier]
    video_references: list[DraftVideoReference]
    reference_images: list[DraftReferenceImage] = Field(default_factory=list)
    draft_version: Identifier
    source_version: Identifier | None
    row_version: Identifier
    created_at: datetime | None
    updated_at: datetime | None

    @field_serializer("created_at", "updated_at", when_used="json")
    def utc_time(self, value):
        return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z") if value else None
