from sqlalchemy import select

from short_drama.core.exceptions import BusinessError, Conflict, WorkflowError
from short_drama.domain import (
    AIModelConfig,
    MediaFile,
    MediaRecycleBin,
    ShotImage,
    ShotScript,
)
from short_drama.schemas import MediaRecycleBinCreate, MediaRecycleBinRead
from short_drama.service.base import BaseService


class MediaRecycleBinService(BaseService):
    model = MediaRecycleBin
    create_schema = MediaRecycleBinCreate
    read_schema = MediaRecycleBinRead
    parent_model = ShotScript
    parent_field = "shot_id"

    def _read(self, entity):
        result = super()._read(entity)
        actor = self.session.info.get("actor")
        if (
            actor
            and self.session.scalar(
                select(MediaFile.created_by).where(MediaFile.id == entity.media_id)
            )
            != actor.user_id
        ):
            result = result.model_copy(update={"model_id": None, "prompt": ""})
        return result

    def _validate_create(self, values):
        kind = "video" if values.get("duration") is not None else "image"
        if kind == "video":
            raise WorkflowError(
                "video_history_required", "视频回收入口已退役，请从视频历史重新选用", 422
            )
        self._validate_media(values["media_id"], kind)
        if values.get("model_id") is not None:
            model = self._require(AIModelConfig, values["model_id"])
            if model.service_type != kind:
                raise BusinessError("Model type does not match recycled media")
        for model in (ShotImage,):
            current = self.session.scalar(
                select(model.id)
                .where(model.shot_id == values["shot_id"], model.media_id == values["media_id"])
                .with_for_update()
            )
            if current is not None:
                raise Conflict("Confirmed media cannot also be in the recycle bin")

    def restore(self, identifier):
        # Import here to keep the two public services independent at module load.
        from short_drama.service.creation.storyboard.images.image import ShotImageService

        with self._transaction():
            entry = self._get_locked(identifier)
            shot = self._require(ShotScript, entry.shot_id)
            if entry.duration is not None:
                raise WorkflowError(
                    "video_history_required", "视频回收入口已退役，请从视频历史重新选用", 422
                )
            service = ShotImageService(self.session)
            values = {
                name: getattr(entry, name)
                for name in service.create_schema.model_fields
                if name not in {"project_id", "context_hash", "first_frame_media_id"}
            }
            values["project_id"] = shot.project_id
            if service.media_kind in {"image", "video"}:
                # Recycle records have no historical context digest. Never borrow the
                # current image's digest: restored images must remain marked stale.
                values["context_hash"] = None
            values = service.create_schema.model_validate(values).model_dump()
            existing = self.session.scalar(
                select(service.model)
                .where(service.model.shot_id == shot.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            return service._read(
                service._write_confirmed(
                    values,
                    shot,
                    existing=existing,
                    historical=True,
                )
            )
