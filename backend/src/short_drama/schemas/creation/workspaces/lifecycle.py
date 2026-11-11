from datetime import datetime

from short_drama.schemas.base import Identifier, ReadModel


class WorkspaceRead(ReadModel):
    id: Identifier
    project_id: Identifier
    sequence: int
    episodes_version: Identifier
    archived_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    created_by: Identifier | None = None
    updated_by: Identifier | None = None
