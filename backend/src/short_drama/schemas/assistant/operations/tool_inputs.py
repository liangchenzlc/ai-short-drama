from typing import Annotated, Literal

from pydantic import Field, model_validator

from short_drama.schemas.assistant.memory.memory import MemoryKind
from short_drama.schemas.assistant.operations.image import ImageCrop
from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.canvas.document.canvas import SourceKey


class DescribeTarget(InputModel):
    model_type: Literal["image", "video", "audio"] | None = Field(
        default=None, description="可选模型类型筛选；省略时返回全部启用的媒体模型。"
    )
    model_offset: Annotated[
        int, Field(ge=0, le=100000, description="模型能力目录的分页偏移，从 0 开始。")
    ] = 0
    model_limit: Annotated[int, Field(ge=1, le=20, description="本页最多读取的模型配置数量。")] = 10
    result_before_id: Identifier | None = Field(
        default=None, description="成果目录游标；使用上一页返回的 next_before_id，首次读取时省略。"
    )
    result_limit: Annotated[
        int, Field(ge=1, le=20, description="本页最多读取的真实成功操作来源数量。")
    ] = 10


class ReadSelectedSubjects(InputModel):
    ids: Annotated[
        list[str],
        Field(
            max_length=16,
            description="当前任务已选入主体的 subject_key；来自选入快照，不是数据库 ID。",
        ),
    ] = Field(default_factory=list)
    character_offset: Annotated[
        int, Field(ge=0, le=1048576, description="主体正文字符分页偏移；每个主体从 0 开始。")
    ] = 0
    character_limit: Annotated[
        int, Field(ge=1, le=6000, description="本次每段最多返回的正文字符数；按响应 next 继续。")
    ] = 4000


class ReadReceipt(InputModel):
    operation_id: Identifier = Field(
        description="当前 scope 或明确交接的真实操作回执 ID；不是 task_id 或 run_id。"
    )
    view: Literal["receipt", "result_page", "saved_entities"] = Field(
        default="receipt",
        description=(
            "receipt 查状态与回执；result_page 分页回读被卸载的原始结果；"
            "saved_entities 回读写入批次实际保存的原生实体当前内容。"
        ),
    )
    ids: Annotated[
        list[SourceKey],
        Field(
            max_length=50,
            description="仅 view=saved_entities 可选；限定要回读的成果 kind:id。",
        ),
    ] = Field(default_factory=list)
    character_offset: Annotated[
        int, Field(ge=0, le=1048576, description="结果正文或成果正文的字符分页偏移，从 0 开始。")
    ] = 0
    character_limit: Annotated[
        int, Field(ge=1, le=6000, description="本页最多读取的字符数；按返回游标继续。")
    ] = 4000


class ReadMemory(InputModel):
    mode: Literal["catalog", "search", "get"] = Field(
        default="get",
        description="catalog 浏览记忆目录；search 按关键词检索摘要；get 按 ids 读取正文。",
    )
    query: Annotated[
        str | None,
        Field(min_length=1, max_length=120, description="mode=search 必填，检索关键词。"),
    ] = None
    ids: Annotated[
        list[Identifier],
        Field(max_length=8, description="mode=get 必填，要读取正文的记忆 ID 列表。"),
    ] = Field(default_factory=list)
    versions: dict[str, Identifier] = Field(
        default_factory=dict,
        description="mode=get 可选，memory_id 到 content_version 的版本核对映射。",
    )
    offset: Annotated[int, Field(ge=0, le=100000, description="目录偏移或长正文字符偏移。")] = 0
    limit: Annotated[int, Field(ge=1, le=50, description="catalog/search 返回的最大条目数。")] = 20
    character_limit: Annotated[
        int, Field(ge=1, le=6000, description="mode=get 单次最多读取的正文字符数。")
    ] = 4000

    @model_validator(mode="after")
    def validate_mode(self):
        if self.mode == "search" and not self.query:
            raise ValueError("mode=search 时必须提供 query")
        if self.mode == "get" and not self.ids:
            raise ValueError("mode=get 时必须提供非空 ids")
        return self


class ReadHistory(InputModel):
    from_seq: Annotated[
        int, Field(ge=1, description="起始消息 seq，包含该位置；使用会话历史中的消息序号。")
    ] = 1
    to_seq: int | None = Field(
        default=None, ge=1, description="可选结束消息 seq，包含该位置；省略时读取到当前最新消息。"
    )
    limit: Annotated[int, Field(ge=1, le=50, description="最多返回的消息数。")] = 20
    character_offset: Annotated[
        int, Field(ge=0, le=60000, description="合并历史正文的字符分页偏移。")
    ] = 0
    character_limit: Annotated[
        int, Field(ge=1, le=6000, description="本段最多返回的正文字符数。")
    ] = 4000


class ReadResource(InputModel):
    ref_id: Annotated[
        str,
        Field(
            min_length=1,
            max_length=240,
            description="当前任务附件/资源目录返回的 ref_id，不是 URI 或存储路径。",
        ),
    ]
    purpose: Annotated[
        str,
        Field(
            min_length=1, max_length=300, description="说明读取资源是为解决当前任务中的什么问题。"
        ),
    ]
    detail: Literal["low", "high", "original"] = Field(
        default="low", description="媒体像素细节级别；文本资源不使用此选项。"
    )
    crop: ImageCrop | None = Field(
        default=None,
        description="可选图像裁剪框 (left, top, right, bottom)，必须有正宽高；按图像坐标。",
    )
    offset: Annotated[
        int, Field(ge=0, le=1048576, description="长文本资源分页字符偏移，从 0 开始。")
    ] = 0
    limit: Annotated[
        int, Field(ge=1, le=6000, description="本次最多读取的文本字符数；媒体读取不按文本分页。")
    ] = 4000


class LoadSkill(InputModel):
    name: Annotated[
        str,
        Field(
            min_length=1,
            max_length=120,
            description="search_skills 或用户选中方法返回的真实方法名。",
        ),
    ]
    content_version: Identifier = Field(
        description="所选方法的冻结内容版本；必须与目录结果完全一致。"
    )
    purpose: Annotated[
        str,
        Field(
            min_length=1,
            max_length=240,
            description="说明此方法如何服务当前任务；影响加载范围审查。",
        ),
    ]


class ReleaseSkill(InputModel):
    activation_id: Identifier = Field(
        description="当前 scope 的 Skill 激活 ID；只可释放 source=auto 的方法。"
    )


class ManageMemory(InputModel):
    action: Literal["remember", "update", "forget", "restore"] = Field(
        description="remember 新增记忆；update 修改正文；forget 遗忘；restore 恢复已遗忘记忆。"
    )
    source_message_ids: Annotated[
        list[Identifier],
        Field(
            min_length=1,
            max_length=8,
            description="本任务已应用的真实用户消息 ID，作为来源依据；不能填助手消息 ID。",
        ),
    ]
    kind: MemoryKind = Field(
        default="setting", description="仅 remember 可选，记忆分类（如 setting/preference/fact）。"
    )
    memory_key: Annotated[
        str | None,
        Field(min_length=1, max_length=120, description="remember 必填，同一主题的稳定键。"),
    ] = None
    title: Annotated[
        str | None,
        Field(min_length=1, max_length=200, description="remember 必填，目录简短标题。"),
    ] = None
    content: Annotated[
        str | None,
        Field(min_length=1, max_length=12000, description="remember/update 必填的记忆正文。"),
    ] = None
    memory_id: Identifier | None = Field(
        default=None, description="update/forget/restore 必填的真实记忆 ID。"
    )
    content_version: Identifier | None = Field(
        default=None, description="update/forget/restore 必填的记忆当前版本。"
    )

    @model_validator(mode="after")
    def validate_action(self):
        if self.action == "remember":
            if not (self.memory_key and self.title and self.content):
                raise ValueError("action=remember 时必须提供 memory_key、title 和 content")
        else:
            if self.memory_id is None or self.content_version is None:
                raise ValueError(f"action={self.action} 时必须提供 memory_id 和 content_version")
            if self.action == "update" and not self.content:
                raise ValueError("action=update 时必须提供新的 content")
            if self.action in {"forget", "restore"} and (
                self.content is not None or self.title is not None or self.memory_key is not None
            ):
                raise ValueError(f"action={self.action} 不接受 content、title 或 memory_key")
        return self


SubjectKey = Annotated[str, Field(pattern=r"^subject:[a-f0-9]{64}$")]
