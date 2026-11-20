from short_drama.core.exceptions import NotFound
from short_drama.dao.creation.storyboard.management.storyboard import advance_shot_version
from short_drama.db.scope.resource_scope import scope_of
from short_drama.domain import ShotImage
from short_drama.schemas import ShotImageCreate, ShotImageRead, ShotImageUpdate
from short_drama.service.base import utcnow
from short_drama.service.creation.storyboard.management.media import ShotMediaService


class ShotImageService(ShotMediaService):
    model = ShotImage
    create_schema = ShotImageCreate
    update_schema = ShotImageUpdate
    read_schema = ShotImageRead
    media_kind = "image"

    def _write_confirmed(self, values, shot, existing=None, historical=False):
        """The image group owns history; this row is only its current projection."""
        media = self._check_values(values, shot, historical=historical, previous=existing)
        if scope_of(self.session, media) != scope_of(self.session, shot):
            raise NotFound("图片不属于目标作品")
        if existing is not None and all(
            getattr(existing, name) == value for name, value in values.items()
        ):
            return existing
        result = (
            self.dao.create(self._creation_audit(values))
            if existing is None
            else self._apply_update(existing, values)
        )
        advance_shot_version(shot)
        shot.updated_at = utcnow()
        shot.updated_by = getattr(self.session.info.get("actor"), "user_id", None)
        self.session.flush()
        return result
