import re
import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, field_serializer, field_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.text import WritingText

SubjectKind = Literal["character", "scene", "prop"]


def name_key(value: str) -> str:
    return re.sub(r"\s|\ufeff", "", unicodedata.normalize("NFKC", value)).lower()


def subject_name(value: str) -> str:
    value = value.strip()
    key = name_key(value)
    if not key:
        raise ValueError("主体名称不能为空白")
    if len(key) > 255:
        raise ValueError("主体名称规范键不能超过 255 字符")
    return value


def summary_text(value: str) -> str:
    if len(value.encode("utf-8")) > 65535:
        raise ValueError("主体简介不能超过 65,535 字节（UTF-8）")
    return value


SubjectName = Annotated[str, Field(max_length=255), AfterValidator(subject_name)]
SubjectSummary = Annotated[str, AfterValidator(summary_text)]


class CharacterProfile(InputModel):
    gender: Annotated[
        Literal["", "未知", "女", "男", "其他"], Field(description="角色性别；空字符串表示未设置。")
    ] = ""
    age: Annotated[WritingText, Field(description="角色年龄设定。")] = ""
    identity: Annotated[WritingText, Field(description="角色身份或职业设定。")] = ""
    role: Annotated[
        Literal["", "主角", "配角", "反派", "群像角色", "其他"],
        Field(description="角色在故事中的作用；空字符串表示未设置。"),
    ] = ""


class SceneProfile(InputModel):
    location: Annotated[
        Literal["", "内景", "外景", "内外景"],
        Field(description="内景或外景类型；空字符串表示未设置。"),
    ] = ""
    time: Annotated[
        Literal["", "清晨", "白天", "黄昏", "夜晚", "不限"],
        Field(description="场景时间；空字符串表示未设置。"),
    ] = ""
    place: Annotated[WritingText, Field(description="场景地点与空间设定。")] = ""
    role: Annotated[
        Literal["", "主要场景", "次要场景", "过渡场景", "其他"],
        Field(description="场景在故事中的作用；空字符串表示未设置。"),
    ] = ""


class PropProfile(InputModel):
    role: Annotated[
        Literal["", "关键道具", "线索道具", "随身物品", "武器", "服饰", "其他"],
        Field(description="道具在故事中的作用；空字符串表示未设置。"),
    ] = ""
    owner: Annotated[WritingText, Field(description="道具所属人物或组织。")] = ""
    material: Annotated[WritingText, Field(description="道具材质。")] = ""
    size: Annotated[WritingText, Field(description="道具尺寸设定。")] = ""


SubjectProfile = CharacterProfile | SceneProfile | PropProfile
PROFILE_MODELS = {"character": CharacterProfile, "scene": SceneProfile, "prop": PropProfile}


class SubjectCreate(InputModel):
    kind: Annotated[SubjectKind, Field(description="主体类型：人物、场景或道具。")]
    name: Annotated[SubjectName, Field(description="主体名称。")]
    summary: Annotated[SubjectSummary, Field(description="主体简要设定。")] = ""
    description: Annotated[
        WritingText, Field(description="主体的稳定外观和详细设定；图片生成指令另存生成设置。")
    ] = ""
    profile: Annotated[SubjectProfile, Field(description="与 kind 对应的结构化主体资料。")] = Field(
        default_factory=dict, validate_default=True
    )

    @field_validator("profile", mode="before")
    @classmethod
    def profile_for_kind(cls, value, info):
        kind = info.data.get("kind")
        return PROFILE_MODELS[kind].model_validate(value) if kind in PROFILE_MODELS else value


class SubjectPatch(InputModel):
    row_version: Annotated[Identifier, Field(description="最近读取的主体 row_version。")]
    name: Annotated[SubjectName | None, Field(description="新的主体名称；省略不修改。")] = None
    summary: Annotated[
        SubjectSummary | None, Field(description="主体简要设定；空字符串清空，省略不修改。")
    ] = None
    description: Annotated[
        WritingText | None, Field(description="主体详细设定；空字符串清空，省略不修改。")
    ] = None
    profile: Annotated[
        SubjectProfile | None, Field(description="同类型主体资料；空对象清空，省略不修改。")
    ] = None
    archived: Annotated[bool | None, Field(description="true 归档，false 恢复；省略不修改。")] = (
        None
    )

    @field_validator("name", "summary", "description", "profile", "archived")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("字段不能为 null；清空文本请使用空字符串，清空资料请使用空对象")
        return value


class SubjectRead(ReadModel):
    id: Identifier
    workspace_id: Identifier
    kind: SubjectKind
    name: str
    summary: str
    description: str
    profile: dict[str, str]
    archived: bool
    row_version: Identifier
    created_at: datetime
    updated_at: datetime
    created_by: Identifier | None
    updated_by: Identifier | None

    @field_serializer("created_at", "updated_at", when_used="json")
    def utc_time(self, value: datetime):
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return aware.isoformat().replace("+00:00", "Z")


class SubjectPage(ReadModel):
    items: list[SubjectRead]
    total: int
    offset: int
    limit: int


class SubjectUsage(ReadModel):
    bound_asset_count: int
    script_match_episode_count: int
