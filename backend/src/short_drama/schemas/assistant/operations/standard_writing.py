"""Writing-domain standard workbench actions: settings, story, episodes, and partial text edit."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from short_drama.schemas.assistant.operations.standard_common import LocalKey, assert_patch_size
from short_drama.schemas.base import Identifier, InputModel
from short_drama.schemas.creation.writing.episodes.episode import EpisodePatch, EpisodeValues
from short_drama.schemas.creation.writing.settings.settings import WorkspaceSettingsPatch
from short_drama.schemas.creation.writing.story.document import StoryDocumentPatch
from short_drama.schemas.projects.management.creation import ProjectName


class TextSpan(InputModel):
    start: Annotated[int, Field(ge=0, description="选区起始字符偏移（含）。")]
    end: Annotated[int, Field(gt=0, description="选区结束字符偏移（不含）。")]

    @model_validator(mode="after")
    def valid_range(self):
        if self.end <= self.start:
            raise ValueError("选区 end 必须大于 start")
        return self


class SaveWorkspaceSettings(InputModel):
    action: Literal["save_workspace_settings"]
    values: Annotated[
        WorkspaceSettingsPatch,
        Field(description="只传本次修改的字段与最近读取的 row_version，不回传未改原文。"),
    ]


class UpdateStoryDocument(InputModel):
    action: Literal["update_story_document"]
    suggested_project_name: ProjectName | None = Field(
        default=None,
        description="首次写入故事梗概或全局大纲时拟定的简短片名；仅未命名项目采用。",
    )
    allow_clear: bool = Field(
        default=False,
        description="默认 false（普通写入请省略此字段）；仅用户明确要求清空已有内容时设 true。",
    )
    patch: Annotated[
        StoryDocumentPatch,
        Field(description="要修改的故事梗概或全局大纲及最近读取的 row_version。"),
    ]


class CreateStandardEpisode(InputModel):
    action: Literal["create_episode"]
    key: Annotated[LocalKey, Field(description="本批唯一创建键；回执返回其真实分集 ID。")]
    values: Annotated[EpisodeValues, Field(description="新分集的标题、大纲和剧本。")]


class UpdateStandardEpisode(InputModel):
    action: Literal["update_episode"]
    episode_id: Annotated[Identifier, Field(description="当前工作台中的分集真实 ID。")]
    allow_clear: bool = Field(
        default=False,
        description="默认 false（普通写入请省略此字段）；仅用户明确要求清空已有内容时设 true。",
    )
    patch: Annotated[
        EpisodePatch, Field(description="整段更新标题、大纲或剧本及最近读取的 row_version。")
    ]


class EditEpisodeText(InputModel):
    action: Literal["edit_episode_text"]
    episode_id: Annotated[Identifier, Field(description="当前工作台中的分集真实 ID。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分集 row_version。")]
    field: Annotated[
        Literal["outline", "script"],
        Field(description="要局部修改的字段：大纲或剧本。"),
    ]
    old_text: Annotated[
        str,
        Field(
            min_length=1,
            max_length=20000,
            description="原文中需替换的连续精确片段；未提供 span 时须在正文中唯一匹配。",
        ),
    ]
    new_text: Annotated[
        str, Field(max_length=20000, description="替换后的新内容；传空字符串表示删除该片段。")
    ]
    span: TextSpan | None = Field(
        default=None,
        description="可选选区坐标；用户选中重复段落时传入以精确定位。",
    )


class DeleteStandardEpisode(InputModel):
    action: Literal["delete_episode"]
    episode_id: Annotated[Identifier, Field(description="要删除的分集真实 ID。")]
    row_version: Annotated[Identifier, Field(description="最近读取的目标分集 row_version。")]


class ReorderStandardEpisodes(InputModel):
    action: Literal["reorder_episodes"]
    episode_ids: Annotated[
        list[Identifier], Field(min_length=1, description="工作台全部分集按最终顺序排列的 ID。")
    ]


WritingAction = Annotated[
    SaveWorkspaceSettings
    | UpdateStoryDocument
    | CreateStandardEpisode
    | UpdateStandardEpisode
    | EditEpisodeText
    | DeleteStandardEpisode
    | ReorderStandardEpisodes,
    Field(discriminator="action"),
]


class EditStandardWriting(InputModel):
    project_id: Annotated[Identifier, Field(description="当前任务冻结目标中的作品 ID。")]
    workspace_id: Annotated[Identifier, Field(description="当前任务冻结目标中的工作台 ID。")]
    episodes_version: Annotated[
        Identifier | None,
        Field(description="最近读取的分集集合版本；新增、删除或重排分集时必填。"),
    ] = None
    actions: Annotated[
        list[WritingAction],
        Field(min_length=1, max_length=30, description="按顺序执行的写作动作；失败整批回滚。"),
    ]

    @model_validator(mode="after")
    def validate_batch(self):
        seen = set()
        for item in self.actions:
            if item.action == "create_episode":
                if item.key in seen:
                    raise ValueError("同批新建分集的 key 不能重复")
                seen.add(item.key)
        if (
            any(
                item.action in {"create_episode", "delete_episode", "reorder_episodes"}
                for item in self.actions
            )
            and self.episodes_version is None
        ):
            raise ValueError("新增、删除或重排分集时必须提供 episodes_version")
        assert_patch_size(self)
        return self
