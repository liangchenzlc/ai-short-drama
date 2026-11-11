import re
import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, field_serializer, field_validator, model_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.creation.writing.script.documents import WritingText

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
    gender: Literal["", "未知", "女", "男", "其他"] = ""
    age: WritingText = ""
    identity: WritingText = ""
    role: Literal["", "主角", "配角", "反派", "群像角色", "其他"] = ""


class SceneProfile(InputModel):
    location: Literal["", "内景", "外景", "内外景"] = ""
    time: Literal["", "清晨", "白天", "黄昏", "夜晚", "不限"] = ""
    place: WritingText = ""
    role: Literal["", "主要场景", "次要场景", "过渡场景", "其他"] = ""


class PropProfile(InputModel):
    role: Literal["", "关键道具", "线索道具", "随身物品", "武器", "服饰", "其他"] = ""
    owner: WritingText = ""
    material: WritingText = ""
    size: WritingText = ""


SubjectProfile = CharacterProfile | SceneProfile | PropProfile
PROFILE_MODELS = {"character": CharacterProfile, "scene": SceneProfile, "prop": PropProfile}


class SubjectCreate(InputModel):
    kind: SubjectKind
    name: SubjectName
    summary: SubjectSummary = ""
    description: WritingText = ""
    profile: SubjectProfile = Field(default_factory=dict, validate_default=True)

    @field_validator("profile", mode="before")
    @classmethod
    def profile_for_kind(cls, value, info):
        kind = info.data.get("kind")
        return PROFILE_MODELS[kind].model_validate(value) if kind in PROFILE_MODELS else value


class SubjectPatch(InputModel):
    row_version: Identifier
    name: SubjectName | None = None
    summary: SubjectSummary | None = None
    description: WritingText | None = None
    profile: SubjectProfile | None = None
    archived: bool | None = None
    rename_mode: Literal["keep_text", "replace_script_mentions"] = "keep_text"

    @field_validator("name", "summary", "description", "profile", "archived")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("字段不能为 null；清空文本请使用空字符串，清空资料请使用空对象")
        return value

    @model_validator(mode="after")
    def rename_requires_name(self):
        if "rename_mode" in self.model_fields_set and "name" not in self.model_fields_set:
            raise ValueError("rename_mode 只能与 name 一起提交")
        return self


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
