"""Current image projection operations share the parent Shot lock."""

from sqlalchemy import select

from short_drama.core.exceptions import BusinessError, Conflict
from short_drama.dao.creation.storyboard.management.storyboard import (
    advance_shot_version,
)
from short_drama.domain import AIModelConfig, MediaFile, ShotScript
from short_drama.service.base import BaseService, utcnow
from short_drama.service.media.files.publication import publish


class ShotMediaService(BaseService):
    parent_model = ShotScript
    parent_field = "shot_id"
    media_kind = None

    def _read(self, entity):
        result = super()._read(entity)
        actor = self.session.info.get("actor")
        if actor:
            owner = self.session.scalar(
                select(MediaFile.created_by).where(MediaFile.id == entity.media_id)
            )
            if owner != actor.user_id:
                result = result.model_copy(
                    update={
                        "model_id": None,
                        "prompt": "",
                    }
                )
        return result

    def _check_values(self, values, shot, historical=False, previous=None):
        if values["project_id"] != shot.project_id:
            raise BusinessError("Media and shot must belong to the same creation")
        media = self._validate_media(values["media_id"], self.media_kind)
        publish(media)
        model_id = values.get("model_id")
        if model_id is not None:
            if historical:
                # The stored media association retains this historical model
                # reference. Read only its type, never another member's private
                # configuration/credentials; new selection still requires ownership.
                table = AIModelConfig.__table__
                service_type = self.session.connection().scalar(
                    select(table.c.service_type).where(table.c.id == model_id)
                )
                if service_type != self.media_kind:
                    raise BusinessError("Model type does not match media")
            elif previous is not None and model_id == previous.model_id:
                model = self._require(AIModelConfig, model_id)
                if model.service_type != self.media_kind:
                    raise BusinessError("Model type does not match media")
            else:
                self._validate_model(model_id, self.media_kind)
        return media

    def create(self, payload):
        values = self.create_schema.model_validate(
            self._payload(self.create_schema, payload)
        ).model_dump()
        with self._transaction():
            shot = self._lock_parent(values)
            current = self.session.scalar(
                select(self.model).where(self.model.shot_id == shot.id).with_for_update()
            )
            if current is not None:
                raise Conflict("Shot already has confirmed media; update the existing result")
            return self._read(self._write_confirmed(values, shot))

    def update(self, identifier, payload):
        changes = self._payload(self.update_schema, payload)
        with self._transaction():
            entity = self._get_locked(identifier)
            shot = self._require(ShotScript, entity.shot_id)
            values = {name: getattr(entity, name) for name in self.create_schema.model_fields}
            values.update(changes)
            values = self.create_schema.model_validate(values).model_dump()
            return self._read(self._write_confirmed(values, shot, existing=entity))

    def delete(self, identifier):
        """Clear the current projection; image groups retain the media history."""
        with self._transaction():
            entity = self._get_locked(identifier)
            shot = self._require(ShotScript, entity.shot_id)
            self.dao.delete(entity)
            shot.updated_at, shot.updated_by = utcnow(), None
            advance_shot_version(shot)
            self.session.flush()
