"""Account-owned memory and version-bound edits; public identities remain strings."""

import re
import unicodedata
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel

MemoryKind = Literal["preference", "correction", "setting", "decision", "reference"]
MemoryText = Annotated[str, Field(min_length=1, max_length=12000)]
Labels = Annotated[list[Annotated[str, Field(min_length=1, max_length=80)]], Field(max_length=16)]


def normalize_memory_key(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip()).casefold()


class MemoryCreate(InputModel):
    kind: MemoryKind
    memory_key: Annotated[str, Field(min_length=1, max_length=160)]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    content: MemoryText
    aliases: Labels = Field(default_factory=list)
    tags: Labels = Field(default_factory=list)
    pinned: bool = False

    @field_validator("memory_key")
    @classmethod
    def normalize_key(cls, value):
        result = normalize_memory_key(value)
        if not result or len(result) > 160 or "\x00" in result:
            raise ValueError("Memory key is empty or invalid")
        return result

    @field_validator("title", "content")
    @classmethod
    def nonblank(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("Memory text cannot be blank")
        return value.strip()

    @field_validator("aliases", "tags")
    @classmethod
    def normalize_labels(cls, values):
        result = list(dict.fromkeys(normalize_memory_key(value) for value in values))
        if any(not value or "\x00" in value for value in result):
            raise ValueError("Memory labels cannot be blank")
        return result


class MemoryPatch(InputModel):
    content_version: Identifier
    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    content: MemoryText | None = None
    aliases: Labels | None = None
    tags: Labels | None = None
    pinned: bool | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        if not self.model_fields_set - {"content_version"}:
            raise ValueError("Memory update is empty")
        for name in self.model_fields_set - {"content_version"}:
            value = getattr(self, name)
            if value is None or isinstance(value, str) and (not value.strip() or "\x00" in value):
                raise ValueError("Memory update has an empty field")
        return self


class MemoryVersion(InputModel):
    content_version: Identifier


class MemoryRead(ReadModel):
    id: Identifier
    kind: MemoryKind
    memory_key: str
    title: str
    content: str
    aliases: list[str]
    tags: list[str]
    pinned: bool
    state: Literal["active", "forgotten", "superseded"]
    origin: Literal["explicit", "extracted"]
    content_version: Identifier
    created_at: datetime
    updated_at: datetime


class MemoryExtraction(InputModel):
    kind: MemoryKind
    memory_key: Annotated[str, Field(min_length=1, max_length=160)]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    content: Annotated[str, Field(min_length=1, max_length=2000)]
    aliases: Labels = Field(default_factory=list)
    tags: Labels = Field(default_factory=list)


class MemoryExtractionResult(InputModel):
    memories: Annotated[list[MemoryExtraction], Field(max_length=6)] = Field(default_factory=list)
