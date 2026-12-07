"""Closed assistant media inputs; account, project and generation identities are trusted."""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from short_drama.schemas.base import Identifier, InputModel, NonnegativeVersion, nonblank
from short_drama.schemas.canvas.document.canvas import SourceKey

MEDIA_USAGE_KEYS = {"image": "images", "video": "videos", "audio": "audio"}


class AssistantImageRequest(InputModel):
    target_kind: Literal["asset", "shot"] = Field(
        description=(
            "图片目标类型：素材图 asset 或分镜图 shot"
            "（仅生成图片；生成分镜视频必须使用 target_kind='shot_video'）。"
        )
    )
    media_kind: Literal["image"] = Field(
        default="image", description="此请求生成图片；固定为 image。"
    )
    target_id: Identifier = Field(description="素材或分镜真实 ID；必须在当前授权范围。")
    expected_settings_version: Identifier = Field(
        description=(
            "save_generation_settings 返回的 settings_version；"
            "模型、提示词与参考图均使用本人已保存设置。"
        )
    )


class AssistantCanvasMediaRequest(InputModel):
    target_kind: Literal["node"] = Field(description="画布节点目标；固定为 node。")
    target_id: SourceKey = Field(description="当前获准画布中的节点 key；不是分镜或数据库 ID。")
    row_version: Identifier = Field(description="节点公共 row_version；来自最近画布读取。")
    private_revision: NonnegativeVersion = Field(
        description="当前用户对此节点的 private_revision；未建私人状态时为 0。"
    )
    media_kind: Literal["image", "video", "audio"] = Field(
        default="image", description="节点本次生成的媒体类型。"
    )
    model_config_id: Identifier = Field(
        description="与 media_kind 匹配的本人启用模型 ID；来自目标模型目录。"
    )
    model_version: Identifier = Field(description="所选模型配置 row_version；来自同一目录项。")
    prompt: Annotated[
        str,
        Field(min_length=1, max_length=4000, description="本次节点媒体生成提示词。"),
        AfterValidator(nonblank),
    ]
    count: Annotated[
        int, Field(strict=True, ge=1, le=4, description="生成张数；video/audio 固定为 1。")
    ] = 1
    reference_media_ids: Annotated[
        list[Identifier],
        Field(
            max_length=30,
            description=(
                "本次获准使用的图片媒体 ID；视频用于 @图片N 多参考"
                "（reference_to_video，与首尾帧互斥），音频不能引用图片。"
            ),
        ),
    ] = Field(default_factory=list)
    video_operation: Literal["text_to_video", "image_to_video", "reference_to_video"] | None = (
        Field(
            default=None,
            description=(
                "视频节点生成模式：首帧/首尾帧用 image_to_video，"
                "@图片N 多参考用 reference_to_video，文生视频用 text_to_video；"
                "省略时按首帧/参考图自动判断。"
            ),
        )
    )
    first_frame_media_id: Identifier | None = Field(
        default=None,
        description=(
            "视频节点首帧图片媒体 ID（image_to_video 像素锁定通道；与 reference_media_ids 互斥）。"
        ),
    )
    last_frame_media_id: Identifier | None = Field(
        default=None,
        description=(
            "视频节点尾帧图片媒体 ID（须与 first_frame_media_id 同时提供，"
            "与 reference_media_ids 互斥）。"
        ),
    )

    @model_validator(mode="after")
    def valid_outputs(self):
        if self.media_kind != "image" and self.count != 1:
            raise ValueError("Native video and audio nodes produce one result per request")
        if self.media_kind == "audio" and self.reference_media_ids:
            raise ValueError("Audio generation does not accept image references")
        if len(set(self.reference_media_ids)) != len(self.reference_media_ids):
            raise ValueError("Reference images must be unique")
        if self.media_kind != "video" and (
            self.video_operation is not None
            or self.first_frame_media_id is not None
            or self.last_frame_media_id is not None
        ):
            raise ValueError("Video frame and operation fields are only valid for video nodes")
        if self.last_frame_media_id is not None and self.first_frame_media_id is None:
            raise ValueError("last_frame_media_id requires first_frame_media_id")
        if self.first_frame_media_id is not None and self.reference_media_ids:
            raise ValueError("first_frame_media_id cannot be combined with reference_media_ids")
        if self.first_frame_media_id is not None and self.video_operation in {
            "text_to_video",
            "reference_to_video",
        }:
            raise ValueError("first_frame_media_id requires image_to_video operation")
        if self.video_operation == "text_to_video" and (
            self.reference_media_ids or self.first_frame_media_id is not None
        ):
            raise ValueError("text_to_video does not accept frame or reference images")
        if self.video_operation == "reference_to_video" and not self.reference_media_ids:
            raise ValueError("reference_to_video requires reference_media_ids")
        if self.video_operation == "image_to_video":
            if self.first_frame_media_id is None and not self.reference_media_ids:
                raise ValueError(
                    "image_to_video requires first_frame_media_id or reference_media_ids"
                )
            if self.first_frame_media_id is None and len(self.reference_media_ids) > 2:
                raise ValueError(
                    "image_to_video accepts at most 2 frames; use reference_to_video for multi-ref"
                )
        return self


class AssistantNativeVoiceVersion(InputModel):
    character_id: Identifier = Field(description="对白中角色的真实素材 ID。")
    row_version: Identifier = Field(description="角色素材 row_version；来自角色读取结果。")
    voice_version: Identifier = Field(description="角色已采用音色版本；来自当前配音读取结果。")


class AssistantShotVideoRequest(InputModel):
    target_kind: Literal["shot_video"] = Field(description="标准分镜视频目标；固定为 shot_video。")
    target_id: Identifier = Field(description="真实分镜 ID；必须属于当前授权项目。")
    row_version: Identifier = Field(description="分镜 row_version；来自最近分镜读取。")
    media_kind: Literal["video"] = Field(
        default="video", description="此请求生成视频；固定为 video。"
    )
    expected_settings_version: Identifier | None = Field(
        default=None,
        description=(
            "save_generation_settings(purpose='storyboard_video') 返回的 settings_version；"
            "传入后直接复用本人已保存的分镜视频提示词、模型与视频参数，"
            "可省略 prompt、model_config_id 与 model_version。"
        ),
    )
    model_config_id: Identifier | None = Field(
        default=None,
        description=(
            "本人启用的视频模型配置 ID；来自目标描述模型目录。"
            "未传 expected_settings_version 时必填；传入时可省略以沿用已保存设置。"
        ),
    )
    model_version: Identifier | None = Field(
        default=None,
        description=(
            "视频模型配置 row_version；来自同一模型目录项。"
            "提供 model_config_id 时必填；仅用 expected_settings_version 时可省略。"
        ),
    )
    prompt: Annotated[
        str | None,
        Field(
            default=None,
            min_length=1,
            max_length=4000,
            description=(
                "该镜头视频生成的补充提示词。用 @图片N 引用实际附件并写清对应素材及用途；"
                "传入 expected_settings_version 时可省略以直接使用已保存的分镜视频提示词。"
            ),
        ),
        AfterValidator(lambda value: nonblank(value) if value is not None else None),
    ] = None
    count: Annotated[
        int,
        Field(strict=True, ge=1, le=1, description="分镜视频每个请求只能生成一个结果，固定为 1。"),
    ] = 1
    reference_media_ids: Annotated[
        list[Identifier],
        Field(
            max_length=30,
            description=(
                "全能多参考图片的媒体 ID（@图片N 从 1 按此顺序编号，与首尾帧通道互斥）；"
                "与 first_frame_media_id 均省略时为文生视频。"
            ),
        ),
    ] = Field(default_factory=list)
    first_frame_media_id: Identifier | None = Field(
        default=None,
        description=(
            "分镜视频首帧图片媒体 ID（首帧/首尾帧像素锁定通道；"
            "与 reference_media_ids 及原生对白互斥）。"
        ),
    )
    last_frame_media_id: Identifier | None = Field(
        default=None,
        description=(
            "分镜视频尾帧图片媒体 ID（须与 first_frame_media_id 同时提供，"
            "与 reference_media_ids 互斥）。"
        ),
    )
    duration_ms: Annotated[
        int | None,
        Field(
            strict=True,
            ge=4000,
            le=30000,
            description="可选视频时长毫秒数（须为整秒，如 5000、10000）；省略沿用分镜时长。",
        ),
    ] = None
    resolution: Literal["480p", "720p", "1080p", "4k"] | None = Field(
        default=None, description="可选视频分辨率；省略沿用默认 720p。"
    )
    native_dialogue_version: NonnegativeVersion | None = Field(
        default=None, description="使用原生对白生成有声视频时的对白文档版本；无此模式时省略。"
    )
    native_voice_versions: Annotated[
        list[AssistantNativeVoiceVersion],
        Field(max_length=2, description="有声视频使用的角色音色身份及版本；需与对白版本配套。"),
    ] = Field(default_factory=list)

    @model_validator(mode="after")
    def native_sources(self):
        if (self.model_config_id is None) != (self.model_version is None):
            raise ValueError("model_config_id and model_version must be provided together")
        if self.expected_settings_version is None and (
            self.prompt is None or self.model_config_id is None or self.model_version is None
        ):
            raise ValueError(
                "expected_settings_version or explicit prompt/model_config_id/"
                "model_version is required"
            )
        if len(set(self.reference_media_ids)) != len(self.reference_media_ids):
            raise ValueError("Reference images must be unique")
        if self.duration_ms is not None and self.duration_ms % 1000 != 0:
            raise ValueError("duration_ms must be a whole number of seconds")
        if self.last_frame_media_id is not None and self.first_frame_media_id is None:
            raise ValueError("last_frame_media_id requires first_frame_media_id")
        if self.first_frame_media_id is not None and (
            self.reference_media_ids or self.native_dialogue_version is not None
        ):
            raise ValueError(
                "first_frame_media_id cannot combine with reference_media_ids or native dialogue"
            )
        if self.native_dialogue_version is None and self.native_voice_versions:
            raise ValueError("Native voices require an explicit dialogue version")
        identifiers = [voice.character_id for voice in self.native_voice_versions]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Native voice characters must be unique")
        return self


class AssistantCharacterVoiceRequest(InputModel):
    target_kind: Literal["character_voice"] = Field(
        description="角色音色设计目标；固定为 character_voice。"
    )
    target_id: Identifier = Field(description="角色素材 ID；来自当前获准角色目录。")
    row_version: Identifier = Field(description="角色素材 row_version；来自最近读取。")
    voice_version: NonnegativeVersion = Field(description="当前采用音色版本；无已采用音色时为 0。")
    media_kind: Literal["audio"] = Field(
        default="audio", description="角色音色生成固定使用 audio。"
    )
    model_config_id: Identifier = Field(
        description="本人启用音频模型配置 ID；来自目标描述模型目录。"
    )
    model_version: Identifier = Field(description="音频模型配置 row_version；来自同一目录项。")
    prompt: Annotated[
        str,
        Field(min_length=1, max_length=500, description="音色设计提示词。"),
        AfterValidator(nonblank),
    ]
    preview_text: Annotated[
        str,
        Field(min_length=15, max_length=200, description="用于评估音色的试听文本。"),
        AfterValidator(nonblank),
    ]
    count: Annotated[
        int, Field(strict=True, ge=1, le=1, description="音色预览每个请求固定生成一个结果。")
    ] = 1
    reference_media_ids: Annotated[
        list[Identifier], Field(max_length=0, description="角色音色不接受参考图片，必须为空。")
    ] = Field(default_factory=list)


class AssistantDialogueAudioRequest(InputModel):
    target_kind: Literal["dialogue_audio"] = Field(
        description="声音时间线台词配音目标；固定为 dialogue_audio。"
    )
    target_id: Annotated[
        str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$", description="声音时间线中真实台词行身份。")
    ]
    row_version: Identifier = Field(description="台词行 row_version；来自当前声音时间线读取。")
    assembly_version: Identifier = Field(description="所属成片时间线版本；来自同一声音快照。")
    timeline_hash: Annotated[
        str, Field(pattern=r"^[a-f0-9]{64}$", description="同一声音快照返回的 timeline_hash。")
    ]
    media_kind: Literal["audio"] = Field(default="audio", description="台词配音固定生成 audio。")
    model_config_id: Identifier = Field(
        description="本人启用音频模型配置 ID；来自目标描述模型目录。"
    )
    model_version: Identifier = Field(description="音频模型配置 row_version；来自同一目录项。")
    count: Annotated[
        int, Field(strict=True, ge=1, le=1, description="单条台词配音固定生成一个结果。")
    ] = 1
    reference_media_ids: Annotated[
        list[Identifier], Field(max_length=0, description="台词配音不接受图片引用，必须为空。")
    ] = Field(default_factory=list)


class SubmitGenerationBatch(InputModel):
    project_id: Identifier = Field(description="已获准项目 ID；来自当前任务目标。")
    canvas_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="画布媒体请求所属的画布 key；标准项目请求省略。",
    )
    requests: Annotated[
        list[
            Annotated[
                AssistantImageRequest
                | AssistantCanvasMediaRequest
                | AssistantShotVideoRequest
                | AssistantCharacterVoiceRequest
                | AssistantDialogueAudioRequest,
                Field(discriminator="target_kind"),
            ]
        ],
        Field(
            min_length=1,
            max_length=16,
            description="一个或多个不同目标的媒体生成请求；target_kind 决定每项字段结构。",
        ),
    ]

    @model_validator(mode="after")
    def unique_targets(self):
        targets = [(item.target_kind, item.target_id) for item in self.requests]
        if len(set(targets)) != len(targets):
            raise ValueError("One batch can generate only one image group per target")
        return self


class GetGenerationStatus(InputModel):
    project_id: Identifier = Field(description="原受理回执中的项目 ID；须与任务所属项目一致。")
    generation_ids: Annotated[
        list[Identifier],
        Field(
            min_length=1,
            max_length=16,
            description="原媒体提交回执返回的 generation_id 列表；不是 async task_id。",
        ),
    ]
