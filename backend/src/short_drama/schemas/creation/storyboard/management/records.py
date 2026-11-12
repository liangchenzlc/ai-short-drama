from datetime import datetime

from short_drama.schemas.base import (
    Identifier,
    ReadModel,
)


class ScriptShotRecordRead(ReadModel):
    id: Identifier
    workspace_id: Identifier
    episode_id: Identifier
    source_row_version: Identifier
    shot_id: Identifier
    batch_id: Identifier
    model_id: Identifier | None = None
    created_at: datetime | None = None
    created_by: Identifier | None = None
