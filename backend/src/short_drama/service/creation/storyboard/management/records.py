"""Generated shot provenance uses the accepted stable Episode and saved version."""

from short_drama.domain import ScriptShotRecord
from short_drama.schemas.creation.storyboard.management.records import ScriptShotRecordRead
from short_drama.service.base import BaseService, utcnow


class ScriptShotRecordService(BaseService):
    model = ScriptShotRecord
    read_schema = ScriptShotRecordRead

    def record_locked(self, episode, shots, *, batch_id, model_id, source_row_version, created_by):
        """Caller validates original scope and owns the Project transaction/lock."""
        return [
            self.dao.create(
                {
                    "workspace_id": episode.workspace_id,
                    "episode_id": episode.id,
                    "source_row_version": source_row_version,
                    "shot_id": shot.id,
                    "batch_id": batch_id,
                    "model_id": model_id,
                    "created_at": utcnow(),
                    "created_by": created_by,
                }
            )
            for shot in shots
        ]
