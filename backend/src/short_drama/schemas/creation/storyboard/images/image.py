from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from short_drama.schemas.base import (
    Identifier,
    InputModel,
    MediumText,
    ReadModel,
    nonblank,
)


class ShotImageCreate(InputModel):
    project_id: Identifier
    shot_id: Identifier
    layout: Literal["single", "four", "five", "nine"] | None = None
    aspect: Literal["16:9", "9:16", "1:1", "4:3", "3:4"] | None = None
    resolution: Annotated[str, Field(max_length=32), AfterValidator(nonblank)] | None = None
    prompt: MediumText | None = None
    media_id: Identifier
    model_id: Identifier | None = None
    context_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None


class ShotImageUpdate(InputModel):
    layout: Literal["single", "four", "five", "nine"] | None = None
    aspect: Literal["16:9", "9:16", "1:1", "4:3", "3:4"] | None = None
    resolution: Annotated[str, Field(max_length=32), AfterValidator(nonblank)] | None = None
    prompt: MediumText | None = None
    media_id: Identifier = None
    model_id: Identifier | None = None
    context_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None


class ShotImageRead(ReadModel):
    id: Identifier
    project_id: Identifier
    shot_id: Identifier
    layout: Literal["single", "four", "five", "nine"] | None
    aspect: Literal["16:9", "9:16", "1:1", "4:3", "3:4"] | None = None
    resolution: Annotated[str, Field(max_length=32), AfterValidator(nonblank)] | None
    prompt: MediumText | None
    media_id: Identifier
    model_id: Identifier | None = None
    context_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: Identifier | None = None
    updated_by: Identifier | None = None
