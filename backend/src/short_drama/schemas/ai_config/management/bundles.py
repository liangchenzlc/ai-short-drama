from typing import Annotated, Literal

from pydantic import Field, SecretStr, model_validator

from short_drama.schemas.ai_config.management.models import RuntimeSecret
from short_drama.schemas.base import Identifier, InputModel, ReadModel
from short_drama.schemas.canvas.models.model_catalog import (
    CanvasChannelHeader,
    validate_channel_headers,
)


class BundleExport(InputModel):
    modelIds: list[Identifier] = Field(min_length=1, max_length=2000)
    mode: Literal["template", "encrypted"] = "template"
    passphrase: Annotated[SecretStr, Field(min_length=12, max_length=1024)] | None = None

    @model_validator(mode="after")
    def password_mode(self):
        if (self.mode == "encrypted") != (self.passphrase is not None):
            raise ValueError("Share password is only required in encrypted mode")
        return self


class BundleChoice(InputModel):
    index: int = Field(ge=0, lt=100)
    action: Literal["link", "new", "skip"]
    connectionId: Identifier | None = None
    name: str | None = Field(default=None, max_length=120)
    apiKey: RuntimeSecret = None
    secretKey: RuntimeSecret = None
    headers: list[CanvasChannelHeader] | None = None
    excluded: list[int] = Field(default_factory=list, max_length=2000)
    variants: dict[int, Annotated[str, Field(min_length=1, max_length=120)]] = Field(
        default_factory=dict, max_length=2000
    )

    @model_validator(mode="after")
    def validate_choice(self):
        if (self.action == "link") != (self.connectionId is not None):
            raise ValueError("Choose the local connection for linking")
        if self.headers is not None:
            validate_channel_headers(self.headers)
        return self


class BundleImport(InputModel):
    preview: str = Field(pattern=r"^[0-9a-f]{64}$")
    choices: list[BundleChoice] = Field(min_length=1, max_length=100)


class BundleModelPreview(ReadModel):
    index: int
    type: str
    displayName: str
    requestModel: str
    protocol: str
    baseUrl: str
    matches: dict[str, Literal["skip", "conflict"]]


class BundleConnectionPreview(ReadModel):
    index: int
    preset: str
    name: str
    baseUrl: str
    hasBundledKey: bool
    needsSecretKey: bool
    headerNames: list[str]
    candidates: list[dict]
    models: list[BundleModelPreview]


class BundlePreview(ReadModel):
    preview: str
    mode: Literal["template", "encrypted"]
    providers: list[BundleConnectionPreview]


class BundleImported(ReadModel):
    model_ids: list[Identifier]
    pending: int
    skipped: int
