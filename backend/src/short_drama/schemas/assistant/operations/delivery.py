"""Only explicitly requested standard-workbench deliverables are checked."""

from typing import Annotated, Literal

from pydantic import Field, PositiveInt, StringConstraints, model_validator

from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.drafts.drafts import DraftPurpose

DeliveryMode = Literal["present", "written"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class ShotDelivery(InputModel):
    ids: list[Identifier] = Field(default_factory=list, max_length=100)
    count: int | None = Field(default=None, ge=1, le=100)
    duration_ms: PositiveInt | None = None
    script: DeliveryMode | None = None
    from_episode_script: bool = False
    assets_by_position: dict[PositiveInt, list[Identifier]] = Field(
        default_factory=dict, max_length=100
    )
    image_prompt: DeliveryMode | None = None
    video_prompt: DeliveryMode | None = None


class PromptReplacement(InputModel):
    purpose: DraftPurpose
    object_id: Identifier


class StandardDelivery(InputModel):
    episode_id: Identifier | None = None
    episode_script: DeliveryMode | None = None
    shots: ShotDelivery | None = None
    asset_ids: list[Identifier] = Field(default_factory=list, max_length=100)
    asset_names: list[Name] = Field(default_factory=list, max_length=100)
    asset_image_prompt: DeliveryMode | None = None
    required_skills: list[Name] = Field(default_factory=list, max_length=8)
    replace_prompts: list[PromptReplacement] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def has_artifacts(self):
        if not (self.episode_script or self.shots or self.asset_ids or self.asset_names):
            raise ValueError("delivery 必须包含本轮要交付的剧本、分镜或素材")
        if self.asset_image_prompt and not (self.asset_ids or self.asset_names):
            raise ValueError("素材提示词需提供素材 ID 或尚未创建的素材名称")
        return self
