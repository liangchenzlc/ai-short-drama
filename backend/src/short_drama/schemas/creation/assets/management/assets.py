from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from short_drama.schemas.base import Identifier, InputModel, MediumText, ReadModel, nonblank
from short_drama.schemas.creation.subjects.subject import SubjectRead


def trimmed(value: str) -> str:
    return value.strip()


Name = Annotated[str, Field(max_length=255), AfterValidator(nonblank), AfterValidator(trimmed)]
AssetKind = Literal["character", "scene", "prop"]


class AssetImageRead(ReadModel):
    media_id: Identifier
    url: str
    width: int | None = None
    height: int | None = None


class AssetCreate(InputModel):
    kind: AssetKind
    name: Name
    subject_id: Identifier | None = None
    prompt: MediumText = ""
    media_id: Identifier | None = None


class AssetUpdate(InputModel):
    row_version: Identifier = None
    kind: AssetKind = None
    name: Name = None
    subject_id: Identifier | None = None
    prompt: MediumText = None
    model_id: Identifier | None = None
    media_id: Identifier | None = None


class AssetPatch(InputModel):
    row_version: Identifier
    kind: AssetKind = None
    name: Name = None
    subject_id: Identifier | None = None
    prompt: MediumText = None

    @model_validator(mode="before")
    @classmethod
    def reject_empty_patch(cls, values):
        if isinstance(values, dict) and not set(values) - {"row_version"}:
            raise ValueError("provide at least one field to update")
        return values


class AssetRead(ReadModel):
    id: Identifier
    project_id: Identifier
    workspace_id: Identifier
    kind: AssetKind
    name: Name
    subject_id: Identifier | None = None
    subject: SubjectRead | None = None
    prompt: MediumText
    row_version: Identifier = 1
    media_id: Identifier | None = None
    current_version_id: Identifier | None = None
    image: AssetImageRead | None = None
    reference_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: Identifier | None = None
    updated_by: Identifier | None = None


class AssetRecordRead(ReadModel):
    """Internal asset facts; public APIs resolve the live Subject separately."""

    id: Identifier
    project_id: Identifier
    workspace_id: Identifier
    kind: AssetKind
    name: Name
    subject_id: Identifier | None = None
    prompt: MediumText
    model_id: Identifier | None = None
    media_id: Identifier | None = None
    row_version: Identifier = 1
    current_version_id: Identifier | None = None
    creation_key: str | None = None
    creation_hash: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: Identifier | None = None
    updated_by: Identifier | None = None
