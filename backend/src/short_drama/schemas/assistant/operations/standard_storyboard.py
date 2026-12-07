"""Storyboard-domain actions for one episode in the standard workbench."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from short_drama.schemas.assistant.operations.standard_common import (
    LocalKey,
    ObjectReference,
    assert_patch_size,
)
from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.storyboard.management.storyboard import (
    StoryboardUpdate,
    StoryboardValues,
)


class StandardShotValues(StoryboardValues):
    asset_ids: Annotated[
        list[Identifier],
        Field(description="分镜关联的已有素材真实 ID 列表。"),
    ] = Field(default_factory=list, max_length=100)


class CreateStandardShot(InputModel):
    action: Literal["create_shot"]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；后续动作可用 $key 引用。")]
    values: Annotated[
        StandardShotValues,
        Field(
            description=(
                "分镜正文、原文摘录 source_excerpt、时长(duration_ms)、景别、运镜与素材。"
            ),
        ),
    ]


class UpdateStandardShot(InputModel):
    action: Literal["update_shot"]
    shot: Annotated[ObjectReference, Field(description="分镜真实 ID，或本批新建分镜的 $key。")]
    patch: Annotated[
        StoryboardUpdate, Field(description="本次修改的分镜字段及最近读取的 row_version。")
    ]


class DeleteStandardShot(InputModel):
    action: Literal["delete_shot"]
    shot: Annotated[ObjectReference, Field(description="要移除的分镜真实 ID 或 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分镜 row_version。")]


class ReorderStandardShots(InputModel):
    action: Literal["reorder_shots"]
    shot_ids: Annotated[
        list[ObjectReference],
        Field(
            min_length=1,
            max_length=500,
            description="本集全部分镜按最终顺序排列的 ID 或 $key。",
        ),
    ]


class SetStandardShotAssets(InputModel):
    action: Literal["set_shot_assets"]
    shot: Annotated[ObjectReference, Field(description="分镜真实 ID 或 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分镜 row_version。")]
    asset_ids: Annotated[
        list[Identifier], Field(max_length=100, description="本镜关联的最终完整素材真实 ID 列表。")
    ]


class ClearShotImage(InputModel):
    action: Literal["clear_current_image"]
    shot: Annotated[ObjectReference, Field(description="要清除当前主图的分镜真实 ID 或 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分镜 row_version。")]

    @property
    def target_kind(self) -> Literal["shot"]:
        return "shot"

    @property
    def target(self) -> ObjectReference:
        return self.shot


StoryboardAction = Annotated[
    CreateStandardShot
    | UpdateStandardShot
    | DeleteStandardShot
    | ReorderStandardShots
    | SetStandardShotAssets
    | ClearShotImage,
    Field(discriminator="action"),
]


class EditStandardStoryboard(InputModel):
    project_id: Annotated[Identifier, Field(description="当前任务冻结目标中的作品 ID。")]
    workspace_id: Annotated[Identifier, Field(description="当前任务冻结目标中的工作台 ID。")]
    episode_id: Annotated[Identifier, Field(description="本次操作所属分集的真实 ID。")]
    shots_version: Annotated[
        Identifier | None,
        Field(description="最近读取的本集分镜集合版本；新增、删除或重排分镜时必填。"),
    ] = None
    actions: Annotated[
        list[StoryboardAction],
        Field(min_length=1, max_length=30, description="按顺序执行的分镜动作；失败整批回滚。"),
    ]

    @model_validator(mode="after")
    def validate_batch(self):
        if sum(item.action == "create_shot" for item in self.actions) > 3:
            raise ValueError("每批最多新建 3 镜；请先核对已保存回执和新的 shots_version 再继续")
        known = set()
        for item in self.actions:
            refs = [getattr(item, "shot", None), *getattr(item, "shot_ids", [])]
            for ref in refs:
                if isinstance(ref, str) and ref[1:] not in known:
                    raise ValueError(f"临时引用 {ref} 必须指向本批更早创建的分镜")
            if item.action == "create_shot":
                if item.key in known:
                    raise ValueError(f"同批分镜创建键 {item.key} 不能重复")
                known.add(item.key)
        if (
            any(
                item.action in {"create_shot", "delete_shot", "reorder_shots"}
                for item in self.actions
            )
            and self.shots_version is None
        ):
            raise ValueError("新增、删除或重排分镜时必须提供 shots_version")
        assert_patch_size(self)
        return self
