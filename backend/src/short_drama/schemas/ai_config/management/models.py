from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, SecretStr, model_validator

from short_drama.schemas.ai_config.management.runtime_profile import (
    ModelRuntimeHeaderRead,
    ModelRuntimeProfile,
)
from short_drama.schemas.base import (
    Identifier,
    InputModel,
    ReadModel,
    nonblank,
)
from short_drama.schemas.canvas.models.model_catalog import (
    MAX_SECRET_BYTES,
    CanvasChannelHeader,
    validate_channel_headers,
)


def validate_runtime_secret(value: SecretStr | None):
    if value is not None and len(value.get_secret_value().encode("utf-8")) > MAX_SECRET_BYTES:
        raise ValueError("runtime secret key exceeds byte limit")
    return value


RuntimeSecret = Annotated[SecretStr | None, AfterValidator(validate_runtime_secret)]


class AIModelConfigToggle(InputModel):
    enabled: Literal[0, 1]
    row_version: Identifier


ServiceType = Literal["text", "image", "video", "audio"]


class ProviderConnectionRead(ReadModel):
    id: Identifier
    preset_key: str
    display_name: str
    base_url: str
    row_version: Identifier
    has_api_key: bool
    has_secret_key: bool = False
    needs_secret_key: bool = False
    headers: list[ModelRuntimeHeaderRead] = Field(default_factory=list)


class ProviderDraft(InputModel):
    id: Identifier | None = None
    row_version: Identifier | None = None
    preset_key: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    display_name: Annotated[str, Field(max_length=120)] | None = None
    base_url: Annotated[str, Field(min_length=1, max_length=2048)] | None = None
    apikey: RuntimeSecret = None
    secret_key: RuntimeSecret = None
    headers: list[CanvasChannelHeader] | None = None

    @model_validator(mode="after")
    def connection_revision(self):
        if self.headers is not None:
            validate_channel_headers(self.headers)
        if self.id is None:
            if not self.preset_key or not self.base_url or self.row_version is not None:
                raise ValueError("New connections require preset and address")
        elif self.row_version is None or "preset_key" in self.model_fields_set:
            raise ValueError("Existing connections require their version and retain their preset")
        if "base_url" in self.model_fields_set and self.base_url is None:
            raise ValueError("Request address cannot be cleared")
        if "headers" in self.model_fields_set and self.headers is None:
            raise ValueError("Use an empty list to clear request headers")
        if self.preset_key == "custom" and not (self.display_name or "").strip():
            raise ValueError("Custom providers require a name")
        return self


class ConfiguredModel(InputModel):
    id: Identifier | None = None
    row_version: Identifier | None = None
    service_type: ServiceType
    name: Annotated[str, Field(min_length=1, max_length=120), AfterValidator(nonblank)]
    model_key: Annotated[str, Field(min_length=1, max_length=255), AfterValidator(nonblank)]
    interface_type: Annotated[str, Field(min_length=1, max_length=120)]
    runtime_profile: ModelRuntimeProfile | None = None

    @model_validator(mode="after")
    def model_revision(self):
        if (self.id is None) != (self.row_version is None):
            raise ValueError("Existing models require their version")
        return self


class ConfigureModels(InputModel):
    connection: ProviderDraft
    models: list[ConfiguredModel] = Field(max_length=100)

    @model_validator(mode="after")
    def require_models_on_create(self):
        if self.connection.id is None and not self.models:
            raise ValueError("Configure at least one model")
        return self


class ConfiguredModelRead(ReadModel):
    id: Identifier
    row_version: Identifier


class ConfigureModelsRead(ReadModel):
    connection: ProviderConnectionRead
    models: list[ConfiguredModelRead]


class AIModelConfigRead(ReadModel):
    owner_user_id: Identifier | None = None
    connection: ProviderConnectionRead
    id: Identifier
    service_type: Literal["text", "image", "video", "audio"]
    name: Annotated[str, Field(max_length=120), AfterValidator(nonblank)]
    model_key: Annotated[str, Field(max_length=255), AfterValidator(nonblank)]
    provider: Annotated[str, Field(max_length=120), AfterValidator(nonblank)]
    base_url: Annotated[str, Field(max_length=2048)]
    enabled: Literal[0, 1]
    is_deleted: Literal[0, 1]
    is_default: Literal[0, 1]
    row_version: Identifier
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: Identifier | None = None
    updated_by: Identifier | None = None
    default_service_type: Annotated[str, Field(max_length=16)] | None = None
    has_api_key: bool = False
    runtime_profile: ModelRuntimeProfile | None = None
    interface_type: str = "auto"
    has_secret_key: bool = False
    headers: list[ModelRuntimeHeaderRead] = Field(default_factory=list)
    credential_source: Literal["manual", "beefapi"] = "manual"


class AIModelConfigDefault(InputModel):
    row_version: Identifier


class ModelInterfaceOption(ReadModel):
    id: str
    label: str
    api_format: str
    requires_secret_key: bool


class ModelProviderOption(ReadModel):
    id: str
    connection_base_url: str
    label: str
    base_url: str
    interface_type: str


class OfficialModelOption(ReadModel):
    id: str
    interface_type: str


class AIModelConfigOptions(ReadModel):
    interfaces: list[ModelInterfaceOption]
    providers: list[ModelProviderOption]
    models: list[OfficialModelOption]
