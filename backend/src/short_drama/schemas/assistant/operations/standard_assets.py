"""Subject and asset library actions for the standard workbench."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from short_drama.schemas.assistant.operations.standard_common import (
    LocalKey,
    ObjectReference,
    assert_patch_size,
)
from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.assets.management.assets import AssetPatch
from short_drama.schemas.creation.assets.management.library import AssetLibraryCreate
from short_drama.schemas.creation.subjects.subject import SubjectCreate, SubjectPatch


class CreateStandardSubject(InputModel):
    action: Literal["create_subject"]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；后续素材可用 $key 绑定此主体。")]
    values: Annotated[SubjectCreate, Field(description="主体类型、名称、简介、设定与扩展资料。")]


class UpdateStandardSubject(InputModel):
    action: Literal["update_subject"]
    subject: Annotated[ObjectReference, Field(description="主体真实 ID，或本批新建主体的 $key。")]
    allow_clear: bool = Field(
        default=False,
        description="默认 false（普通写入请省略此字段）；仅明确清空已有设定描述时设 true。",
    )
    patch: Annotated[SubjectPatch, Field(description="本次修改的字段及最近读取的 row_version。")]


class StandardAssetValues(AssetLibraryCreate):
    subject_id: Annotated[
        ObjectReference | None,
        Field(description="同类型主体真实 ID 或 $key；同一角色不同形态须复用同一主体。"),
    ] = None


class StandardAssetPatch(AssetPatch):
    subject_id: Annotated[
        ObjectReference | None, Field(description="绑定同类型主体 ID 或 $key；传 null 解除绑定。")
    ] = None


class CreateStandardAsset(InputModel):
    action: Literal["create_asset"]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；回执返回真实素材 ID。")]
    values: Annotated[StandardAssetValues, Field(description="素材类型、形态名及可选主体绑定。")]


class UpdateStandardAsset(InputModel):
    action: Literal["update_asset"]
    asset: Annotated[ObjectReference, Field(description="素材真实 ID，或本批新建素材的 $key。")]
    patch: Annotated[
        StandardAssetPatch,
        Field(description="本次修改的字段及最近读取的 row_version。"),
    ]


class DeleteStandardAsset(InputModel):
    action: Literal["delete_asset"]
    asset: Annotated[ObjectReference, Field(description="要删除的素材真实 ID 或 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标素材 row_version。")]


class ClearAssetImage(InputModel):
    action: Literal["clear_current_image"]
    asset: Annotated[ObjectReference, Field(description="要清除当前主图的素材真实 ID 或 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标素材 row_version。")]

    @property
    def target_kind(self) -> Literal["asset"]:
        return "asset"

    @property
    def target(self) -> ObjectReference:
        return self.asset


AssetAction = Annotated[
    CreateStandardSubject
    | UpdateStandardSubject
    | CreateStandardAsset
    | UpdateStandardAsset
    | DeleteStandardAsset
    | ClearAssetImage,
    Field(discriminator="action"),
]


class EditStandardAssets(InputModel):
    project_id: Annotated[Identifier, Field(description="当前任务冻结目标中的作品 ID。")]
    workspace_id: Annotated[Identifier, Field(description="当前任务冻结目标中的工作台 ID。")]
    actions: Annotated[
        list[AssetAction],
        Field(min_length=1, max_length=30, description="按顺序执行的主体/素材动作；失败整批回滚。"),
    ]

    @model_validator(mode="after")
    def validate_batch(self):
        known = {}
        for item in self.actions:
            refs = [
                (getattr(item, "subject", None), "subject"),
                (getattr(item, "asset", None), "asset"),
            ]
            content = getattr(item, "values", getattr(item, "patch", None))
            refs.append((getattr(content, "subject_id", None), "subject"))
            for ref, kind in refs:
                if isinstance(ref, str) and known.get(ref[1:]) != kind:
                    raise ValueError(f"临时引用 {ref} 必须指向本批更早创建的同类型 {kind}")
            if item.action in {"create_subject", "create_asset"}:
                if item.key in known:
                    raise ValueError(f"同批创建键 {item.key} 不能重复")
                known[item.key] = item.action.removeprefix("create_")
        assert_patch_size(self)
        return self
