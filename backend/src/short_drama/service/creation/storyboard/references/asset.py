from short_drama.dao.creation.storyboard.management.storyboard import (
    advance_shot_version,
    require_shot_version,
)
from short_drama.schemas.creation.storyboard.references.asset import ShotAssetsReplace
from short_drama.service.base import utcnow
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService


class ShotAssetService(ProjectStoryboardService):
    def replace(self, project_id, workspace_id, episode_id, shot_id, payload):
        data = ShotAssetsReplace.model_validate(payload)
        with self._transaction():
            creation, episode = self._scope(project_id, workspace_id, episode_id, for_update=True)
            shot = self._scoped_shot(creation, episode, shot_id, for_update=True)
            self._writable(creation, episode)
            self.replace_locked(shot, data.asset_ids, row_version=data.row_version)
            return self._shot(creation, shot)

    def replace_locked(self, shot, asset_ids, *, row_version):
        require_shot_version(shot, row_version)
        self.dao.require_workspace_assets(shot.workspace_id, asset_ids)
        if self.dao.asset_ids(shot.id) != sorted(asset_ids):
            self.dao.replace_assets(shot, asset_ids, utcnow())
            advance_shot_version(shot)
            shot.updated_at = utcnow()
            self.session.flush()
