"""Author-private candidates; adopted works are shared through the native workflow."""

from datetime import datetime
from typing import Any, Literal

from short_drama.schemas.base import (
    Identifier,
    InputModel,
    ReadModel,
)

ArtifactKind = Literal[
    "text_proposal",
    "script_candidate",
    "asset_patch",
    "shot_patch",
    "extraction_candidate",
    "storyboard_candidate",
    "image_candidate",
    "video_candidate",
]
ArtifactStatus = Literal["ready", "applied", "rejected", "archived"]


class ArtifactSource(ReadModel):
    project_id: Identifier
    workspace_id: Identifier | None = None
    episode_id: Identifier | None = None
    source_row_version: Identifier | None = None
    target_kind: Literal["project", "asset", "shot"] = "project"
    target_id: Identifier | None = None
    target_row_version: Identifier | None = None
    model_name: str | None = None
    generated_at: datetime | None = None


class PatchDifference(ReadModel):
    field: str
    before: Any
    after: Any


class ArtifactSummary(ReadModel):
    id: Identifier
    project_id: Identifier
    workspace_id: Identifier | None
    episode_id: Identifier | None
    kind: ArtifactKind
    status: ArtifactStatus
    row_version: Identifier
    preview: str
    source_snapshot: ArtifactSource
    generation_task_id: Identifier | None
    media_asset_id: Identifier | None
    media_id: Identifier | None
    target_asset_id: Identifier | None
    target_shot_id: Identifier | None
    created_by: Identifier
    applied_by: Identifier | None
    applied_at: datetime | None
    apply_receipt: dict | None
    created_at: datetime
    updated_at: datetime


class ArtifactRead(ArtifactSummary):
    content: str | None
    patch: dict | None
    diff: list[PatchDifference]


class ArtifactAdopt(InputModel):
    row_version: Identifier
    content_version: Identifier
    storyboard_version: Identifier | None = None
    target_row_version: Identifier | None = None
    native_review: dict | None = None
