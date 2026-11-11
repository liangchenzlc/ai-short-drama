from short_drama.core.exceptions import NotFound
from short_drama.dao.creation.storyboard.management.storyboard import (
    advance_shot_version,
    require_shot_version,
)
from short_drama.service.base import utcnow
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService


class ShotScriptService(ProjectStoryboardService):
    def apply_patch_locked(self, creation, shot, values, expected=None):
        """Caller holds the correct Project lock and transaction, including its receipt."""
        if shot.deleted_at is not None:
            raise NotFound("Shot does not exist")
        creation, episode = self._scope(
            creation.id, shot.workspace_id, shot.episode_id, for_update=True
        )
        self._writable(creation, episode)
        if expected is not None:
            require_shot_version(shot, expected)
        changes = {name: value for name, value in values.items() if getattr(shot, name) != value}
        if changes:
            advance_shot_version(shot)
            self._apply_update(shot, changes | {"updated_at": utcnow()})
        return shot
