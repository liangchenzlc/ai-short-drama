"""Director proposals and user-only shooting controls."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.storyboard.management.script import ShotSizeEnum

DirectorMode = Literal["manual", "automatic"]
DirectorMedia = Literal["image", "video"]
Prompt = Annotated[str, StringConstraints(max_length=4000)]


class DirectorShotValues(InputModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    shot_size: ShotSizeEnum | None = Field(
        default=None,
        description="仅用现有枚举；中近景等细分景别写入 camera，枚举取最接近值或留空。",
    )
    action: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    camera: Annotated[str, StringConstraints(max_length=1000)] = ""
    duration_seconds: int = Field(strict=True, ge=1, le=60)
    image_prompt: Prompt = ""
    video_prompt: Prompt = ""
    reason: Annotated[str, StringConstraints(max_length=500)] = ""
    reference_ids: list[Identifier] = Field(default_factory=list, max_length=9)
    inherit_scene_references: bool = True
    first_frame_id: Identifier | None = None

    @field_validator("reference_ids")
    @classmethod
    def distinct_references(cls, ids):
        if len(ids) != len(set(ids)):
            raise ValueError("参考素材不能重复")
        return ids


class DirectorShotVersion(InputModel):
    shot_id: Identifier
    revision: Identifier


class DirectorShotEdit(DirectorShotVersion):
    values: DirectorShotValues


class DirectorProposal(InputModel):
    episode_id: Identifier | None = Field(
        default=None,
        description="短剧工作台首次建拍摄计划时的目标分集 ID；若任务已绑定分集或仅有一集可省略。",
    )
    review_edits: bool = Field(
        default=False,
        description="用户要求先预览/审阅再应用镜头修改时设 true；默认 false。",
    )
    shots: list[DirectorShotValues] | None = Field(default=None, min_length=1, max_length=100)
    edits: list[DirectorShotEdit] | None = Field(default=None, min_length=1, max_length=16)

    @model_validator(mode="after")
    def one_action(self):
        if (self.shots is None) == (self.edits is None):
            raise ValueError("首次提交 shots，局部修改提交 edits，二者不能同时出现")
        return self


class DirectorSelection(InputModel):
    shots: list[DirectorShotVersion] = Field(min_length=1, max_length=100)

    @field_validator("shots")
    @classmethod
    def distinct_shots(cls, shots):
        if len({shot.shot_id for shot in shots}) != len(shots):
            raise ValueError("镜头不能重复")
        return shots


class DirectorEditSelection(DirectorSelection):
    prompts_only: bool = False


class DirectorGenerationStep(DirectorShotVersion):
    kind: DirectorMedia
    model_id: Identifier
    model_revision: Identifier
    after_image_shot_id: Identifier | None = None
    redo_generation_id: Identifier | None = None


class DirectorApproval(InputModel):
    mode: DirectorMode
    scene_revision: Identifier
    steps: list[DirectorGenerationStep] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def batch_scope(self):
        keys = {(step.shot_id, step.kind) for step in self.steps}
        if len({shot_id for shot_id, _ in keys}) > 16 or len(keys) != len(self.steps):
            raise ValueError("单批最多 16 镜，每镜同类媒体只能生成一次")
        if any(step.redo_generation_id for step in self.steps) and len(self.steps) != 1:
            raise ValueError("重新生成每次仅限一镜")
        if self.mode == "manual" and len({step.kind for step in self.steps}) != 1:
            raise ValueError("手动模式请按媒体类型分别确认")
        for step in self.steps:
            if step.after_image_shot_id is not None and (
                self.mode != "automatic"
                or step.kind != "video"
                or (step.after_image_shot_id, "image") not in keys
            ):
                raise ValueError("视频的前置图片必须在同一自动批次中明确批准")
        return self


class DirectorSceneEdit(InputModel):
    revision: Identifier
    reference_ids: list[Identifier] = Field(default_factory=list, max_length=9)
    direction: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class DirectorSceneRead(ReadModel):
    revision: Identifier
    reference_ids: list[Identifier]
    direction: str


class DirectorProposalDecision(InputModel):
    proposal_id: Identifier
    decision: Literal["apply", "dismiss", "undo"]


class DirectorProposalRead(ReadModel):
    id: Identifier
    before: dict[str, DirectorShotValues]
    edits: list[DirectorShotEdit]


class DirectorDraftUndoRead(ReadModel):
    id: Identifier
    shots: list[DirectorShotVersion]


class DirectorModeChange(InputModel):
    mode: Literal["manual"]


class DirectorAdoption(InputModel):
    shot_id: Identifier
    generation_id: Identifier


class DirectorSkillRead(ReadModel):
    id: str
    name: str
    content_version: Identifier


class DirectorReference(ReadModel):
    id: Identifier
    name: str
    node_id: str | None = None
    asset_id: Identifier | None = None
    preview_url: str | None = None


class DirectorResult(ReadModel):
    generation_id: Identifier
    kind: DirectorMedia
    status: Literal["generating", "succeeded", "failed", "unknown"]
    destination_id: str
    version: int
    revision: Identifier
    adopted: bool = False
    can_redo: bool = False
    media_id: Identifier | None = None
    preview_url: str | None = None
    duration_ms: int | None = None
    error: str | None = None


class DirectorStepRead(ReadModel):
    kind: DirectorMedia
    status: Literal["queued", "waiting", "blocked"]
    message: str | None = None


class DirectorAdoptedVideo(ReadModel):
    media_id: Identifier
    destination_id: str
    preview_url: str | None = None
    duration_ms: int | None = None


class DirectorShotRead(DirectorShotValues):
    id: Identifier
    revision: Identifier
    built: bool
    target_id: str | None
    pending: bool
    error: str | None
    results: list[DirectorResult]
    steps: list[DirectorStepRead]
    adopted_video: DirectorAdoptedVideo | None = None


class DirectorModelRead(ReadModel):
    id: Identifier
    name: str
    revision: Identifier
    kind: DirectorMedia
    reference_images: bool = False
    first_frame: bool = False


class DirectorPlanRead(ReadModel):
    revision: Identifier
    mode: DirectorMode
    skill: DirectorSkillRead | None = None
    shots: list[DirectorShotRead]
    references: list[DirectorReference]
    models: list[DirectorModelRead]
    pending: bool
    proposal: DirectorProposalRead | None = None
    draft_undo: DirectorDraftUndoRead | None = None
    scene: DirectorSceneRead
