from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue

from short_drama.schemas.base import ReadModel


class GenerationErrorRead(ReadModel):
    code: str
    message: str
    http_status: int | None = Field(default=None, exclude_if=lambda value: value is None)


class GenerationConfigRead(ReadModel):
    id: str
    name: str | None
    model_key: str | None
    provider: str | None


class GenerationDisplayContextRead(ReadModel):
    project: str | None
    subject: str
    scope: str


class GenerationTaskRead(ReadModel):
    generation_id: str
    image_group_id: str | None
    service_type: Literal["text", "image", "video", "audio"]
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    next_action: Literal["submit", "poll", "save"] | None
    config: GenerationConfigRead
    source: dict[str, JsonValue] | None
    display_context: GenerationDisplayContextRead
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: GenerationErrorRead | None
    can_cancel: bool
    initiated_by: str | None
    can_retry: bool
    batch_id: str | None
    can_resume: bool
    cancel_requested: bool
    retry_of_id: str | None


class GenerationTextRead(ReadModel):
    record_id: str
    content: str
    finish_reason: str | None


class GenerationAssetRead(ReadModel):
    asset_id: str
    record_id: str
    media_id: str
    media_type: Literal["image", "video", "audio"]
    name: str
    row_version: str


class GenerationWarningRead(ReadModel):
    code: str
    message: str
    output_index: int


class GenerationResultRead(ReadModel):
    business: dict[str, JsonValue] | None
    text: GenerationTextRead | None
    assets: list[GenerationAssetRead]
    partial: bool
    warnings: list[GenerationWarningRead]


class GenerationDetailRead(GenerationTaskRead):
    input: dict[str, JsonValue] | None
    parameters: dict[str, JsonValue]
    resolved_parameters: dict[str, JsonValue]
    result: GenerationResultRead
    source_snapshot: dict[str, JsonValue] | None
    effective_prompt: str | None


class GenerationRecordRead(ReadModel):
    record_id: str
    call_no: int
    status: str
    adapter: str | None
    provider_task_id: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: GenerationErrorRead | None
    usage: dict[str, int | float | bool]
    finish_reason: str | None


class GenerationRecordsRead(ReadModel):
    items: list[GenerationRecordRead]
