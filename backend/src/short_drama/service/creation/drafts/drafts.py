"""私人生成草稿：可信本人、对象范围、版本冲突与锁内冻结。"""

from copy import deepcopy

from pydantic import TypeAdapter
from sqlalchemy import select

from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.core.identity import require_actor
from short_drama.dao.creation.drafts.drafts import UserCreationDraftDAO
from short_drama.domain import (
    Asset,
    ImageGroup,
    ImageGroupItem,
    MediaFile,
    Project,
    ShotAsset,
    ShotImage,
    UserCreationDraft,
)
from short_drama.schemas.base import UINT64_MAX, parse_identifier
from short_drama.schemas.creation.drafts.drafts import (
    DraftImageSettings,
    DraftPurpose,
    DraftVideoSettings,
    UserCreationDraftCreate,
    UserCreationDraftRead,
    UserCreationDraftSave,
    draft_prompt_limit,
)
from short_drama.schemas.generations.admission.generation import ImageParameters
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.media.files.storage import StorageService

PURPOSE_KIND = {
    "asset_image": "image",
    "storyboard_image": "image",
    "storyboard_video": "video",
}
SCENE_PURPOSE = {
    "asset_image": "asset_image",
    "shot_image": "storyboard_image",
    "shot_video": "storyboard_video",
}


class UserCreationDraftService(BaseService):
    model = UserCreationDraft
    read_schema = UserCreationDraftRead

    def __init__(self, session, settings=None, storage=None):
        super().__init__(session)
        self.dao = UserCreationDraftDAO(session)
        self.storage = (
            StorageService(storage, settings) if storage is not None and settings else None
        )

    def _scope(self, project_id, workspace_id, purpose, object_id, *, writable=False):
        actor = require_actor(self.session)
        project_id, workspace_id, object_id = map(
            parse_identifier, (project_id, workspace_id, object_id)
        )
        creation = self._require(Project, project_id, for_update=writable)
        workspace = require_workspace(self.session, creation.id, workspace_id)
        purpose = TypeAdapter(DraftPurpose).validate_python(purpose)
        obj = self.dao.object_for_scope(
            creation.id, workspace.id, object_id, purpose, for_update=writable
        )
        if obj is None:
            raise NotFound("Creation object does not exist in this workspace")
        if writable:
            require_workspace(self.session, creation.id, workspace.id, writable=True)
        return actor, creation, obj

    @staticmethod
    def _source_version(obj, purpose):
        return obj.row_version

    def _validate_content(self, purpose, values, project_id, workspace_id, user_id):
        maximum = draft_prompt_limit(purpose)
        if len(values.get("input_text", "")) > maximum:
            raise WorkflowError(
                "invalid_creation_draft", f"当前生成用途的输入不能超过 {maximum} 字符", 422
            )
        if values.get("model_config_id") is not None:
            self._validate_model(values["model_config_id"], PURPOSE_KIND[purpose])
        image = purpose in {"asset_image", "storyboard_image"}
        video = purpose == "storyboard_video"
        if (
            not image
            and values.get("image_settings") is not None
            or not video
            and values.get("video_settings") is not None
            or not image
            and values.get("reference_media_ids")
            or not video
            and values.get("video_references")
        ):
            raise WorkflowError("invalid_creation_draft", "草稿参数与生成用途不一致", 422)
        from short_drama.db.scope.resource_scope import scope_of

        ids = list(dict.fromkeys(map(str, values.get("reference_media_ids") or [])))
        for identifier in ids:
            media = self._validate_media(identifier, "image")
            if not media.storage_locator.startswith("minio://") or scope_of(
                self.session, media
            ) not in {(user_id, None), (None, project_id)}:
                raise NotFound("参考图不可用于当前私人草稿")
        values["reference_media_ids"] = ids
        references = []
        for item in values.get("video_references") or []:
            key = "asset_id" if item["type"] == "asset" else "media_id"
            identifier = int(item[key])
            if key == "asset_id":
                asset = self.dao.object_for_scope(
                    project_id, workspace_id, identifier, "asset_image"
                )
                if asset is None:
                    raise NotFound("视频参考素材不属于当前项目")
            else:
                media = self._validate_media(identifier, "image")
                if scope_of(self.session, media) not in {(user_id, None), (None, project_id)}:
                    raise NotFound("视频参考图片不可用于当前项目")
                shot_id = int(values["object_id"])
                adopted = self.session.scalar(
                    select(ShotImage.id).where(
                        ShotImage.shot_id == shot_id, ShotImage.media_id == identifier
                    )
                )
                grouped = self.session.scalar(
                    select(ImageGroupItem.id)
                    .join(ImageGroup, ImageGroup.id == ImageGroupItem.group_id)
                    .where(ImageGroup.shot_id == shot_id, ImageGroupItem.media_id == identifier)
                )
                if adopted is None and grouped is None:
                    raise NotFound("参考图片不属于当前分镜")
            reference = {"type": item["type"], key: str(identifier)}
            if reference not in references:
                references.append(reference)
        values["video_references"] = references

    def _read(self, row):
        values = {
            key: getattr(row, key) for key in self.read_schema.model_fields if hasattr(row, key)
        }
        ids = [int(value) for value in row.reference_media_ids or []]
        media = (
            {m.id: m for m in self.session.scalars(select(MediaFile).where(MediaFile.id.in_(ids)))}
            if ids
            else {}
        )
        from short_drama.service.creation.assets.images.image_context import (
            asset_reference_name,
            assets_by_reference_media,
        )

        assets = assets_by_reference_media(self.session, row.project_id, row.workspace_id, ids)
        values["reference_images"] = [
            {
                "media_id": str(m.id),
                "name": asset_reference_name(asset) if (asset := assets.get(str(m.id))) else None,
                "width": m.width,
                "height": m.height,
                "url": self.storage.download_url(m.storage_locator) if self.storage else None,
            }
            for identifier in ids
            if (m := media.get(identifier)) is not None
        ]
        return self.read_schema.model_validate(values)

    def get_for_scope(self, project_id, workspace_id, purpose, object_id):
        with self._transaction(read_only=True):
            return self.get_for_scope_locked(project_id, workspace_id, purpose, object_id)

    def get_for_scope_locked(self, project_id, workspace_id, purpose, object_id):
        actor, _creation, obj = self._scope(project_id, workspace_id, purpose, object_id)
        row = self.dao.scoped(actor.user_id, obj.workspace_id, obj.id, purpose)
        return self._read(row) if row else None

    def summaries_locked(self, workspace_id, purpose, object_ids):
        actor = self.session.info.get("actor")
        return self.dao.summaries(actor.user_id, workspace_id, purpose, object_ids) if actor else {}

    def generation_settings_locked(self, project_id, workspace_id, purpose, object_id):
        actor, _project, obj = self._scope(project_id, workspace_id, purpose, object_id)
        row = self.dao.scoped(actor.user_id, obj.workspace_id, obj.id, purpose)
        return self.generation_settings_read(project_id, workspace_id, purpose, object_id, row)

    def generation_settings_read(self, project_id, workspace_id, purpose, object_id, row):
        if row is not None:
            values = self._read(row).model_dump(mode="json")
            values["settings_version"] = values.pop("draft_version")
            return values
        defaults = (
            {"video_settings": DraftVideoSettings()}
            if purpose == "storyboard_video"
            else {"image_settings": DraftImageSettings()}
        )
        values = UserCreationDraftCreate(object_id=object_id, purpose=purpose, **defaults)
        return {
            **values.model_dump(mode="json"),
            "id": None,
            "project_id": str(project_id),
            "workspace_id": str(workspace_id),
            "row_version": None,
            "settings_version": None,
            "source_version": None,
        }

    def save_for_scope(self, project_id, workspace_id, purpose, object_id, payload):
        with self._transaction():
            return self.save_for_scope_locked(project_id, workspace_id, purpose, object_id, payload)

    def remove_for_scope_locked(self, project_id, workspace_id, purpose, object_id):
        actor, _creation, obj = self._scope(
            project_id, workspace_id, purpose, object_id, writable=True
        )
        row = self.dao.scoped(actor.user_id, obj.workspace_id, obj.id, purpose, for_update=True)
        if row is not None:
            self.dao.delete(row)

    def save_for_scope_locked(self, project_id, workspace_id, purpose, object_id, payload):
        values = self._payload(UserCreationDraftSave, payload)
        expected = values.pop("row_version", None)
        actor, creation, obj = self._scope(
            project_id, workspace_id, purpose, object_id, writable=True
        )
        row = self.dao.scoped(actor.user_id, obj.workspace_id, obj.id, purpose, for_update=True)
        if row is None:
            if expected is not None:
                raise WorkflowError(
                    "draft_version_conflict", "Draft does not exist; reload before saving"
                )
            merged = {"object_id": obj.id, "purpose": purpose, **values}
        else:
            if row.row_version != expected:
                raise WorkflowError(
                    "draft_version_conflict",
                    "Draft changed; preserve input and reload",
                    details={"current_version": str(row.row_version)},
                )
            merged = {
                key: deepcopy(getattr(row, key)) for key in UserCreationDraftCreate.model_fields
            }
            merged.update(values)
        parsed = UserCreationDraftCreate.model_validate(merged)
        merged = parsed.model_dump()
        merged["video_references"] = parsed.model_dump(mode="json")["video_references"]
        if row is None and purpose == "storyboard_video" and "video_references" not in values:
            assets = self.session.scalars(
                select(Asset)
                .join(ShotAsset, ShotAsset.asset_id == Asset.id)
                .where(ShotAsset.shot_id == obj.id, Asset.media_id.is_not(None))
                .order_by(Asset.id)
            )
            merged["video_references"] = [
                {"type": "asset", "asset_id": str(asset.id)} for asset in assets
            ]
        self._validate_content(purpose, merged, creation.id, obj.workspace_id, actor.user_id)
        merged["source_version"] = self._source_version(obj, purpose)
        if row is None:
            merged.update(
                user_id=actor.user_id,
                project_id=creation.id,
                workspace_id=obj.workspace_id,
                row_version=1,
                draft_version=1,
            )
            return self._read(self.dao.create(self._creation_audit(merged)))
        changed = {key: value for key, value in merged.items() if getattr(row, key) != value}
        if row.row_version >= UINT64_MAX or changed and row.draft_version >= UINT64_MAX:
            raise Conflict("Draft version exhausted")
        changed.update(
            row_version=row.row_version + 1,
            draft_version=row.draft_version + int(bool(changed)),
            updated_at=utcnow(),
        )
        self.dao.update(row, changed)
        return self._read(row)

    def freeze_for_generation(self, request, *, model_override=None):
        source = request.get("source") or {}
        if not source.get("draft_id"):
            return request
        actor = require_actor(self.session)
        row = self.dao.owned(actor.user_id, int(source["draft_id"]))
        if row is None:
            raise NotFound("私人生成草稿不存在")
        purpose = SCENE_PURPOSE.get(source["scene"])
        object_id = source.get("asset_id") or source.get("shot_id") or source.get("project_id")
        if (
            purpose != row.purpose
            or str(object_id) != str(row.object_id)
            or source.get("project_id")
            and str(source["project_id"]) != str(row.project_id)
            or str(source.get("workspace_id")) != str(row.workspace_id)
        ):
            raise WorkflowError(
                "creation_draft_scope_mismatch", "私人草稿不属于此对象和生成用途", 422
            )
        _, creation, obj = self._scope(
            row.project_id, row.workspace_id, purpose, row.object_id, writable=True
        )
        # 保存与生成统一按项目、对象、草稿加锁，避免两条路径交叉等待。
        row = self.dao.owned(actor.user_id, int(source["draft_id"]), for_update=True)
        if row is None:
            raise NotFound("私人生成草稿不存在")
        if row.draft_version != int(source["draft_version"]):
            raise WorkflowError("draft_version_conflict", "私人生成参数已变化，请保存并核对")
        if request.get("project_id") and int(request["project_id"]) != creation.id:
            raise NotFound("私人草稿不属于请求项目")
        selected_model = model_override or row.model_config_id
        if selected_model is None:
            raise WorkflowError("creation_draft_model_required", "请选择可用的生成模型", 422)
        if (
            model_override is None
            and request.get("config_id")
            and int(request["config_id"]) != row.model_config_id
        ):
            raise WorkflowError(
                "creation_draft_model_mismatch", "请求模型与已保存私人草稿不一致", 422
            )
        values = {key: deepcopy(getattr(row, key)) for key in UserCreationDraftCreate.model_fields}
        values["model_config_id"] = int(selected_model)
        self._validate_content(purpose, values, creation.id, obj.workspace_id, actor.user_id)
        request["config_id"] = str(selected_model)
        request["creation_draft_snapshot"] = {
            **values,
            "id": str(row.id),
            "object_id": str(row.object_id),
            "workspace_id": str(row.workspace_id),
            "model_config_id": str(selected_model),
            "draft_version": str(row.draft_version),
            "source_version": str(row.source_version) if row.source_version is not None else None,
            "current_source_version": str(self._source_version(obj, purpose)),
        }
        if purpose in {"asset_image", "storyboard_image"}:
            request["input"] = {
                "prompt": row.input_text,
                "reference_media_ids": values["reference_media_ids"],
            }
            request["parameters"] = ImageParameters(
                **{
                    key: value
                    for key, value in (row.image_settings or {}).items()
                    if key != "layout"
                }
            ).model_dump(mode="json")
        return request
