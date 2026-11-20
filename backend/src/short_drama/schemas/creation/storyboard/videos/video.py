from datetime import datetime

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.media.files.files import MediaFileRead


class CurrentVideoSet(InputModel):
    row_version: Identifier
    video_id: Identifier


class ShotVideoRead(ReadModel):
    id: Identifier
    project_id: Identifier
    shot_id: Identifier
    media_id: Identifier
    is_current: bool
    media: MediaFileRead
    url: str | None = None
    record_id: Identifier | None = None
    request_duration_ms: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: Identifier | None = None
    updated_by: Identifier | None = None


class ShotVideoPage(ReadModel):
    items: list[ShotVideoRead]
    total: int
    offset: int
    limit: int
