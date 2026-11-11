from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from short_drama.schemas.base import (
    Identifier,
    InputModel,
    MediumText,
    PositiveUInt32,
    ReadModel,
)

ShotSizeEnum = Literal[
    "full_shot", "medium_shot", "close_up", "extreme_close_up", "wide_shot", "two_shot"
]
ShotTitle = Annotated[str, Field(max_length=255)]
ShotDetails = dict[
    Literal["camera_angle", "camera_movement", "dialogue_note", "sound"],
    Annotated[str, Field(max_length=4000)],
]


class ShotScriptCreate(InputModel):
    episode_number: int = Field(default=1, strict=True, ge=1, le=1000)
    project_id: Identifier
    position: PositiveUInt32
    script: MediumText = ""
    details: ShotDetails = Field(default_factory=dict)
    duration_ms: int = Field(default=3000, strict=True, ge=1000, le=3600000, multiple_of=1000)
    title: ShotTitle = ""
    shot_size: ShotSizeEnum | None = None


class ShotScriptUpdate(InputModel):
    position: PositiveUInt32 = None
    script: MediumText = None
    details: ShotDetails = None
    duration_ms: int = Field(default=None, strict=True, ge=1000, le=3600000, multiple_of=1000)
    title: ShotTitle = None
    shot_size: ShotSizeEnum | None = None
    row_version: Identifier = None


class ShotScriptRead(ReadModel):
    episode_number: int = 1
    id: Identifier
    project_id: Identifier
    position: PositiveUInt32
    script: MediumText
    details: ShotDetails = Field(default_factory=dict)
    duration_ms: int = 3000
    title: ShotTitle = ""
    shot_size: ShotSizeEnum | None = None
    source_excerpt: MediumText = ""
    row_version: Identifier = 1
    image_settings: dict | None = None
    video_prompt: MediumText = ""
    video_settings: dict | None = None
    deleted_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: Identifier | None = None
    updated_by: Identifier | None = None
