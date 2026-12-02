"""Bounded native workspace actions; identity and receipts remain server-owned."""

import json
from typing import Annotated, Literal

from pydantic import Field, model_validator

from short_drama.ai.prompts.registry import asset_prompt_presets
from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.assets.management.assets import AssetPatch
from short_drama.schemas.creation.assets.management.library import AssetLibraryCreate
from short_drama.schemas.creation.drafts.drafts import DraftPurpose, UserCreationDraftSave
from short_drama.schemas.creation.storyboard.management.storyboard import (
    StoryboardUpdate,
    StoryboardValues,
)
from short_drama.schemas.creation.subjects.subject import SubjectCreate, SubjectPatch
from short_drama.schemas.creation.writing.episodes.episode import EpisodePatch, EpisodeValues
from short_drama.schemas.creation.writing.settings.settings import WorkspaceSettingsPatch
from short_drama.schemas.creation.writing.story.document import StoryDocumentPatch

LocalKey = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")]
ObjectReference = Identifier | Annotated[str, Field(pattern=r"^\$[A-Za-z][A-Za-z0-9_-]{0,39}$")]


class SaveWorkspaceSettings(InputModel):
    action: Annotated[
        Literal["save_workspace_settings"],
        Field(description="修改创作方式、剧集、画幅或风格；固定为 save_workspace_settings。"),
    ]
    values: Annotated[
        WorkspaceSettingsPatch,
        Field(description="只提供修改的字段及最近读取的 row_version；不要回传未修改的原文。"),
    ]


class UpdateStoryDocument(InputModel):
    action: Annotated[
        Literal["update_story_document"],
        Field(description="修改故事文档；固定为 update_story_document。"),
    ]
    patch: Annotated[
        StoryDocumentPatch, Field(description="本次修改的故事字段及最近读取的 row_version。")
    ]


class CreateStandardEpisode(InputModel):
    action: Annotated[
        Literal["create_episode"], Field(description="新建分集；固定为 create_episode。")
    ]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；回执返回其真实分集 ID。")]
    values: Annotated[EpisodeValues, Field(description="新分集的标题、大纲和剧本。")]


class UpdateStandardEpisode(InputModel):
    action: Annotated[
        Literal["update_episode"], Field(description="修改分集；固定为 update_episode。")
    ]
    episode_id: Annotated[Identifier, Field(description="当前授权工作台中的分集真实 ID。")]
    patch: Annotated[
        EpisodePatch, Field(description="本次修改的分集字段及最近读取的 row_version。")
    ]


class DeleteStandardEpisode(InputModel):
    action: Annotated[
        Literal["delete_episode"], Field(description="删除分集及其分镜；固定为 delete_episode。")
    ]
    episode_id: Annotated[Identifier, Field(description="要删除的已授权分集真实 ID。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分集 row_version。")]


class ReorderStandardEpisodes(InputModel):
    action: Annotated[
        Literal["reorder_episodes"], Field(description="重排分集；固定为 reorder_episodes。")
    ]
    episode_ids: Annotated[
        list[Identifier], Field(description="工作台所有分集的真实 ID，按最终完整顺序提供。")
    ]


class CreateStandardSubject(InputModel):
    action: Annotated[
        Literal["create_subject"], Field(description="新建主体；固定为 create_subject。")
    ]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；后续主体引用使用 $key。")]
    values: Annotated[SubjectCreate, Field(description="主体类型、名称、设定及对应类型资料。")]


class UpdateStandardSubject(InputModel):
    action: Annotated[
        Literal["update_subject"], Field(description="修改或归档主体；固定为 update_subject。")
    ]
    subject: Annotated[
        ObjectReference, Field(description="主体真实 ID，或本批更早创建主体的 $key。")
    ]
    patch: Annotated[
        SubjectPatch, Field(description="本次修改的主体字段及最近读取的 row_version。")
    ]


class StandardAssetValues(AssetLibraryCreate):
    subject_id: Annotated[
        ObjectReference | None,
        Field(description="同类型主体真实 ID 或 $key；同一角色的不同形态必须复用同一主体。"),
    ] = None


class StandardAssetPatch(AssetPatch):
    subject_id: Annotated[
        ObjectReference | None, Field(description="绑定同类型主体 ID 或 $key；显式 null 解除绑定。")
    ] = None


class CreateStandardAsset(InputModel):
    action: Annotated[
        Literal["create_asset"], Field(description="新建真实素材；固定为 create_asset。")
    ]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；后续素材引用使用 $key。")]
    values: Annotated[
        StandardAssetValues, Field(description="素材类型、名称及可选的同类型主体绑定。")
    ]


class UpdateStandardAsset(InputModel):
    action: Annotated[Literal["update_asset"], Field(description="修改素材；固定为 update_asset。")]
    asset: Annotated[ObjectReference, Field(description="素材真实 ID，或本批更早创建素材的 $key。")]
    patch: Annotated[
        StandardAssetPatch, Field(description="本次修改的素材字段及最近读取的 row_version。")
    ]


class DeleteStandardAsset(InputModel):
    action: Annotated[
        Literal["delete_asset"],
        Field(description="删除素材并移除其分镜关联；固定为 delete_asset。"),
    ]
    asset: Annotated[ObjectReference, Field(description="素材真实 ID，或本批更早创建素材的 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标素材 row_version。")]


class StandardShotValues(StoryboardValues):
    asset_ids: Annotated[
        list[ObjectReference],
        Field(description="分镜关联的完整素材列表；允许真实 ID 或先前创建素材的 $key。"),
    ] = Field(default_factory=list, max_length=100)


class CreateStandardShot(InputModel):
    action: Annotated[
        Literal["create_shot"], Field(description="在外层指定分集新建分镜；固定为 create_shot。")
    ]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；后续分镜引用使用 $key。")]
    values: Annotated[
        StandardShotValues,
        Field(description="分镜正文、对应剧本原文、时长、景别、运镜和素材关联。"),
    ]


class UpdateStandardShot(InputModel):
    action: Annotated[
        Literal["update_shot"], Field(description="修改分镜内容；固定为 update_shot。")
    ]
    shot: Annotated[ObjectReference, Field(description="分镜真实 ID，或本批更早创建分镜的 $key。")]
    patch: Annotated[
        StoryboardUpdate, Field(description="本次修改的分镜字段及最近读取的 row_version。")
    ]


class DeleteStandardShot(InputModel):
    action: Annotated[Literal["delete_shot"], Field(description="移除分镜；固定为 delete_shot。")]
    shot: Annotated[ObjectReference, Field(description="分镜真实 ID，或本批更早创建分镜的 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分镜 row_version。")]


class ReorderStandardShots(InputModel):
    action: Annotated[
        Literal["reorder_shots"], Field(description="重排本集分镜；固定为 reorder_shots。")
    ]
    shot_ids: Annotated[
        list[ObjectReference],
        Field(description="本集所有分镜的完整最终顺序；允许真实 ID 或先前创建的 $key。"),
    ] = Field(max_length=500)


class SetStandardShotAssets(InputModel):
    action: Annotated[
        Literal["set_shot_assets"], Field(description="替换分镜素材关联；固定为 set_shot_assets。")
    ]
    shot: Annotated[ObjectReference, Field(description="分镜真实 ID，或本批更早创建分镜的 $key。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分镜 row_version。")]
    asset_ids: Annotated[
        list[ObjectReference],
        Field(description="最终完整素材关联；允许真实 ID 或先前创建素材的 $key。"),
    ] = Field(max_length=100)


class SaveGenerationSettings(InputModel):
    action: Annotated[
        Literal["save_generation_settings"],
        Field(description="保存本人生成提示词或设置；固定为 save_generation_settings。"),
    ]
    purpose: Annotated[
        DraftPurpose,
        Field(
            description="素材图 asset_image、分镜图 storyboard_image 或分镜视频 storyboard_video。"
        ),
    ]
    object: Annotated[
        ObjectReference, Field(description="对应素材或分镜真实 ID，或本批更早创建对象的 $key。")
    ]
    values: Annotated[
        UserCreationDraftSave,
        Field(description="本人生成设置；已有记录须提供最近读取的 row_version。"),
    ]
    preset_id: Annotated[
        str | None,
        Field(
            max_length=48,
            description="仅素材图可选；将预设占位词追加到提示词。可用 ID："
            + "、".join(f"{preset['label']}={preset['id']}" for preset in asset_prompt_presets()),
        ),
    ] = None
    reference_asset_ids: Annotated[
        list[ObjectReference],
        Field(description="素材图或分镜图引用的已有素材 ID 或 $key，按顺序追加其当前主图。"),
    ] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def validate_image_options(self):
        if self.preset_id is not None and self.purpose != "asset_image":
            raise ValueError("出图预设仅用于素材图")
        if self.reference_asset_ids and self.purpose == "storyboard_video":
            raise ValueError("分镜视频请使用 values.video_references")
        return self


class ClearCurrentImage(InputModel):
    action: Annotated[
        Literal["clear_current_image"],
        Field(description="移除当前采用图片，保留历史候选；固定为 clear_current_image。"),
    ]
    target_kind: Annotated[
        Literal["asset", "shot"], Field(description="要清除当前图片的素材 asset 或分镜 shot。")
    ]
    target: Annotated[
        ObjectReference, Field(description="对应对象真实 ID，或本批更早创建对象的 $key。")
    ]
    row_version: Annotated[Identifier, Field(description="最近读取的目标对象 row_version。")]


StandardAction = Annotated[
    SaveWorkspaceSettings
    | UpdateStoryDocument
    | CreateStandardEpisode
    | UpdateStandardEpisode
    | DeleteStandardEpisode
    | ReorderStandardEpisodes
    | CreateStandardSubject
    | UpdateStandardSubject
    | CreateStandardAsset
    | UpdateStandardAsset
    | DeleteStandardAsset
    | CreateStandardShot
    | UpdateStandardShot
    | DeleteStandardShot
    | ReorderStandardShots
    | SetStandardShotAssets
    | SaveGenerationSettings
    | ClearCurrentImage,
    Field(discriminator="action"),
]


class ApplyStandardPatch(InputModel):
    project_id: Annotated[Identifier, Field(description="当前任务冻结目标中的作品 ID。")]
    workspace_id: Annotated[Identifier, Field(description="当前任务冻结目标中的工作台 ID。")]
    episode_id: Annotated[
        Identifier | None, Field(description="分镜动作所属分集的真实 ID；涉及分镜时必填。")
    ] = None
    episodes_version: Annotated[
        Identifier | None, Field(description="最近读取的分集集合版本；创建、删除或重排分集时必填。")
    ] = None
    shots_version: Annotated[
        Identifier | None,
        Field(description="最近读取的本集分镜集合版本；创建、移除或重排分镜时必填。"),
    ] = None
    actions: Annotated[
        Annotated[list[StandardAction], Field(min_length=1, max_length=50)],
        Field(description="按顺序执行的原生编辑动作；任一步失败则整批回滚。"),
    ]

    @model_validator(mode="after")
    def validate_batch(self):
        if sum(item.action == "create_shot" for item in self.actions) > 3:
            raise ValueError("每批最多新建 3 镜；先核对已保存批次和新的 shots_version，再继续")
        known = {}
        for item in self.actions:
            references = [
                (getattr(item, kind, None), kind) for kind in ("subject", "asset", "shot")
            ]
            content = getattr(item, "values", getattr(item, "patch", None))
            references.append((getattr(content, "subject_id", None), "subject"))
            references.extend((ref, "asset") for ref in getattr(content, "asset_ids", []))
            references.extend((ref, "asset") for ref in getattr(item, "asset_ids", []))
            references.extend((ref, "shot") for ref in getattr(item, "shot_ids", []))
            if item.action == "save_generation_settings":
                references.append(
                    (item.object, "asset" if item.purpose == "asset_image" else "shot")
                )
                references.extend((ref, "asset") for ref in item.reference_asset_ids)
            if item.action == "clear_current_image":
                references.append((item.target, item.target_kind))
            for reference, kind in references:
                if isinstance(reference, str) and known.get(reference[1:]) != kind:
                    raise ValueError(
                        "temporary reference must identify an earlier object of its kind"
                    )
            if item.action in {"create_episode", "create_subject", "create_asset", "create_shot"}:
                if item.key in known:
                    raise ValueError("creation keys must be unique")
                known[item.key] = item.action.removeprefix("create_")
            if (
                item.action
                in {"create_shot", "update_shot", "delete_shot", "reorder_shots", "set_shot_assets"}
                or item.action == "save_generation_settings"
                and item.purpose != "asset_image"
                or item.action == "clear_current_image"
                and item.target_kind == "shot"
            ) and self.episode_id is None:
                raise ValueError("shot actions require episode_id")
        if (
            any(
                item.action in {"create_shot", "delete_shot", "reorder_shots"}
                for item in self.actions
            )
            and self.shots_version is None
        ):
            raise ValueError("shot collection changes require shots_version")
        if (
            any(
                item.action in {"create_episode", "delete_episode", "reorder_episodes"}
                for item in self.actions
            )
            and self.episodes_version is None
        ):
            raise ValueError("episode collection changes require episodes_version")
        if (
            len(json.dumps(self.model_dump(mode="json"), ensure_ascii=False).encode("utf-8"))
            > 1048576
        ):
            raise ValueError("structural patch exceeds 1 MiB")
        return self
