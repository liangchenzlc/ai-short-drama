"""Generation prompt and settings batch schema for standard workbench assets and shots."""

from typing import Annotated

from pydantic import Field, model_validator

from short_drama.ai.prompts.registry import asset_prompt_presets
from short_drama.schemas.assistant.operations.standard_common import assert_patch_size
from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.drafts.drafts import DraftPurpose, UserCreationDraftSave


class GenerationSettingsItem(InputModel):
    purpose: Annotated[
        DraftPurpose,
        Field(description="用途：asset_image、storyboard_image 或 storyboard_video。"),
    ]
    object_id: Annotated[Identifier, Field(description="目标素材或分镜的真实 ID。")]
    values: Annotated[
        UserCreationDraftSave,
        Field(description="本人生成提示词与参数；首次 row_version=null，已有记录须匹配版本。"),
    ]
    preset_id: Annotated[
        str | None,
        Field(
            max_length=48,
            description="仅素材图可选，将预设词追加到提示词。可用 ID："
            + "、".join(f"{preset['label']}={preset['id']}" for preset in asset_prompt_presets()),
        ),
    ] = None
    reference_asset_ids: Annotated[
        list[Identifier],
        Field(description="素材图或分镜图引用的已有素材 ID，按顺序追加其当前主图。"),
    ] = Field(default_factory=list, max_length=16)
    overwrite_prompt: bool = Field(
        default=False,
        description="目标已有非空提示词时默认保留；仅在用户明确要求改写提示词时设 true。",
    )

    @property
    def action(self) -> str:
        return "save_generation_settings"

    @property
    def object(self) -> Identifier:
        return self.object_id

    @model_validator(mode="after")
    def validate_options(self):
        if self.preset_id is not None and self.purpose != "asset_image":
            raise ValueError("出图预设 preset_id 仅用于素材图 asset_image")
        if self.reference_asset_ids and self.purpose == "storyboard_video":
            raise ValueError("分镜视频请使用 values.video_references，不使用 reference_asset_ids")
        return self


class SaveStandardGenerationSettings(InputModel):
    project_id: Annotated[Identifier, Field(description="当前任务冻结目标中的作品 ID。")]
    workspace_id: Annotated[Identifier, Field(description="当前任务冻结目标中的工作台 ID。")]
    episode_id: Annotated[
        Identifier | None,
        Field(description="涉及分镜图或分镜视频时必填，为所属分集真实 ID。"),
    ] = None
    items: Annotated[
        list[GenerationSettingsItem],
        Field(min_length=1, max_length=10, description="待保存的生成设置列表，同事务提交。"),
    ]

    @property
    def actions(self) -> list[GenerationSettingsItem]:
        return self.items

    @model_validator(mode="after")
    def validate_batch(self):
        if any(item.purpose != "asset_image" for item in self.items) and self.episode_id is None:
            raise ValueError("保存分镜图或分镜视频设置时必须提供 episode_id")
        assert_patch_size(self)
        return self
