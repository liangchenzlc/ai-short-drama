"""Closed native workspace queries; identity and authority remain server-owned."""

from typing import Annotated, Literal

from pydantic import Field

from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.assets.management.assets import AssetKind
from short_drama.schemas.creation.drafts.drafts import DraftPurpose
from short_drama.schemas.creation.subjects.subject import SubjectKind


class WorkspaceContextQuery(InputModel):
    kind: Annotated[
        Literal["workspace_context"],
        Field(description="读取工作台设定、故事及目录摘要；固定为 workspace_context。"),
    ]


class DirectoryQuery(InputModel):
    offset: Annotated[int, Field(description="目录起始位置，从 0 开始。")] = Field(default=0, ge=0)
    limit: Annotated[int, Field(description="本页最多返回的对象数。")] = Field(
        default=20, ge=1, le=100
    )


class EpisodesQuery(DirectoryQuery):
    kind: Annotated[Literal["episodes"], Field(description="读取分集目录；固定为 episodes。")]


class EpisodeQuery(InputModel):
    kind: Annotated[Literal["episode"], Field(description="读取一个分集；固定为 episode。")]
    episode_id: Annotated[Identifier, Field(description="当前授权工作台中的分集真实 ID。")]


class SubjectsQuery(DirectoryQuery):
    kind: Annotated[Literal["subjects"], Field(description="读取主体目录；固定为 subjects。")]
    subject_kind: Annotated[SubjectKind | None, Field(description="可选主体类型筛选。")] = None
    archived: Annotated[bool, Field(description="是否读取已归档主体；默认读取未归档主体。")] = False


class SubjectQuery(InputModel):
    kind: Annotated[Literal["subject"], Field(description="读取一个主体；固定为 subject。")]
    subject_id: Annotated[Identifier, Field(description="当前授权工作台中的主体真实 ID。")]


class AssetsQuery(DirectoryQuery):
    kind: Annotated[Literal["assets"], Field(description="读取素材目录；固定为 assets。")]
    asset_kind: Annotated[AssetKind | None, Field(description="可选素材类型筛选。")] = None
    subject_id: Annotated[Identifier | None, Field(description="可选的绑定主体 ID 筛选。")] = None
    q: Annotated[str, Field(description="可选素材名称搜索词；空字符串不过滤。")] = Field(
        default="", max_length=120
    )


class AssetQuery(InputModel):
    kind: Annotated[Literal["asset"], Field(description="读取一个素材；固定为 asset。")]
    asset_id: Annotated[Identifier, Field(description="当前授权工作台中的素材真实 ID。")]


class ShotsQuery(DirectoryQuery):
    kind: Annotated[Literal["shots"], Field(description="读取指定分集的分镜目录；固定为 shots。")]
    episode_id: Annotated[Identifier, Field(description="分镜所属分集的真实 ID。")]


class ShotQuery(InputModel):
    kind: Annotated[Literal["shot"], Field(description="读取一个分镜；固定为 shot。")]
    episode_id: Annotated[Identifier, Field(description="目标分镜所属分集的真实 ID。")]
    shot_id: Annotated[Identifier, Field(description="当前授权分集中的分镜真实 ID。")]


class GenerationSettingsQuery(InputModel):
    kind: Annotated[
        Literal["generation_settings"],
        Field(description="读取本人生成设置；固定为 generation_settings。"),
    ]
    purpose: Annotated[
        DraftPurpose,
        Field(description="素材图、分镜图或分镜视频的生成用途。"),
    ]
    object_ids: list[Identifier] = Field(
        min_length=1, max_length=20, description="同用途的真实素材或分镜 ID，一次读取。"
    )


WorkspaceQuery = Annotated[
    WorkspaceContextQuery
    | EpisodesQuery
    | EpisodeQuery
    | SubjectsQuery
    | SubjectQuery
    | AssetsQuery
    | AssetQuery
    | ShotsQuery
    | ShotQuery
    | GenerationSettingsQuery,
    Field(discriminator="kind"),
]
WORKSPACE_QUERY_KINDS = (
    "workspace_context",
    "episodes",
    "episode",
    "subjects",
    "subject",
    "assets",
    "asset",
    "shots",
    "shot",
    "generation_settings",
)


class ReadStandardWorkspace(InputModel):
    project_id: Identifier = Field(description="当前任务冻结目标中的作品 ID。")
    workspace_id: Identifier = Field(
        description="当前任务冻结目标中的工作台 ID，不随页面切换改变。"
    )
    query: WorkspaceQuery = Field(description="选择一种原生查询；目录与单个对象分别读取。")
    character_offset: int = Field(default=0, ge=0, description="每个正文文本字段的字符偏移。")
    character_limit: int = Field(
        default=4000, ge=1, le=6000, description="每个正文文本字段本次最多读取的字符数。"
    )
