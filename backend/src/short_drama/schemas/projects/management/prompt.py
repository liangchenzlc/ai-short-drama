import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from short_drama.schemas.assistant.context.context import SkillSelection
from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.settings.settings import (
    DramaOrigin,
    DramaStyle,
    EpisodeCount,
)
from short_drama.schemas.creation.writing.text import WritingText

PROMPT_MATERIAL_LIMIT = 12
PromptCanvasKind = Literal["agent", "image", "video", "audio"]
PromptUploadKind = Literal["text", "image", "video", "audio"]


class PromptDramaSettings(InputModel):
    origin: DramaOrigin | None
    visual_style: DramaStyle
    aspect_ratio: Literal["9:16", "16:9"]
    format: Literal["single", "series"]
    planned_episode_count: EpisodeCount

    @model_validator(mode="after")
    def matching_episode_count(self):
        if (self.format == "single") != (self.planned_episode_count == 1):
            raise ValueError("单集项目须为 1 集，多集项目须为 2–100 集")
        return self


class PromptReference(InputModel):
    token: Annotated[str, Field(min_length=2, max_length=270, pattern=r"^@[^\r\n]+$")]


class PromptMediaReference(PromptReference):
    media_id: Identifier

    @property
    def material_id(self):
        return self.media_id


class PromptUploadReference(PromptReference):
    upload_id: Identifier

    @property
    def material_id(self):
        return self.upload_id


PromptIds = Annotated[list[Identifier], Field(max_length=PROMPT_MATERIAL_LIMIT)]


class PromptProjectCreate(InputModel):
    workspace_mode: Literal["standard", "infinite_canvas"]
    canvas_kind: PromptCanvasKind | None = None
    prompt: Annotated[str, Field(max_length=32000)] = ""
    source_text: WritingText = ""
    model_config_id: Identifier
    settings: PromptDramaSettings | None = None
    format_explicit: bool = False
    count_explicit: bool = False
    skill: SkillSelection | None = None
    media_attachment_ids: PromptIds = Field(default_factory=list)
    upload_ids: PromptIds = Field(default_factory=list)
    source_upload_ids: PromptIds = Field(default_factory=list)
    media_references: Annotated[
        list[PromptMediaReference | PromptUploadReference], Field(max_length=PROMPT_MATERIAL_LIMIT)
    ] = Field(default_factory=list)

    @property
    def has_document_source(self) -> bool:
        return self.settings is not None and self.settings.origin in ("novel", "script")

    @property
    def material_upload_ids(self):
        return list(
            dict.fromkeys(
                [
                    *self.upload_ids,
                    *(
                        item.upload_id
                        for item in self.media_references
                        if isinstance(item, PromptUploadReference)
                    ),
                ]
            )
        )

    def _reference_pattern(self):
        tokens = sorted((item.token for item in self.media_references), key=len, reverse=True)
        return re.compile("|".join(map(re.escape, tokens)))

    def prompt_without_references(self):
        return (
            self._reference_pattern().sub(" ", self.prompt)
            if self.media_references
            else self.prompt
        )

    @model_validator(mode="after")
    def creation_input(self):
        drama = self.workspace_mode == "standard"
        if drama != (self.settings is not None) or drama == (self.canvas_kind is not None):
            raise ValueError("创作类型与项目模式不匹配")
        if self.has_document_source:
            if not self.source_upload_ids and not self.source_text.strip():
                raise ValueError("请上传或粘贴创作原文")
            if len(self.prompt) > 31900:
                raise ValueError("创作要求不能超过 31,900 字")
        elif self.source_upload_ids or (self.source_text and not drama):
            raise ValueError("当前创作方式不接收原文")
        if not drama and (self.format_explicit or self.count_explicit):
            raise ValueError("只有短剧可设置剧集规格")
        reference_ids = [item.material_id for item in self.media_references]
        tokens = {item.token for item in self.media_references}
        uploads = [*self.upload_ids, *self.source_upload_ids]
        if any(
            len(set(ids)) != len(ids) for ids in (uploads, self.media_attachment_ids, reference_ids)
        ):
            raise ValueError("素材不能重复")
        if (
            len(uploads) + len(self.media_attachment_ids) + len(reference_ids)
            > PROMPT_MATERIAL_LIMIT
        ):
            raise ValueError("素材和引用合计最多 12 项")
        if len(tokens) != len(reference_ids) or (
            tokens and tokens != set(self._reference_pattern().findall(self.prompt))
        ):
            raise ValueError("素材引用须在创作内容中出现且名称不重复")
        if not self.has_document_source and not self.prompt_without_references().strip():
            raise ValueError("请写下创作内容，不要只发送素材引用")
        return self


class PromptUploadRead(ReadModel):
    upload_id: Identifier
    kind: PromptUploadKind
    text_characters: int


class PromptReceipt(ReadModel):
    project_id: Identifier


class PromptConversationReceipt(PromptReceipt):
    conversation_id: Identifier
    message_id: Identifier


class PromptAgentReceipt(PromptConversationReceipt):
    destination: Literal["canvas_agent"] = "canvas_agent"
    workspace_mode: Literal["infinite_canvas"] = "infinite_canvas"
    canvas_source_key: str


class PromptNodeReceipt(PromptReceipt):
    destination: Literal["canvas_node"] = "canvas_node"
    workspace_mode: Literal["infinite_canvas"] = "infinite_canvas"
    canvas_source_key: str
    node_id: str


class PromptDramaReceipt(PromptConversationReceipt):
    destination: Literal["short_drama"] = "short_drama"
    workspace_mode: Literal["standard"] = "standard"
    workspace_id: Identifier


PromptProjectReceipt = Annotated[
    PromptAgentReceipt | PromptNodeReceipt | PromptDramaReceipt, Field(discriminator="destination")
]
