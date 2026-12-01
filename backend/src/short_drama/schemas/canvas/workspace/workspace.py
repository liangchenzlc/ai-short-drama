"""Hosted canvas preferences contain selections, never provider credentials."""

import json
from typing import Literal

from pydantic import Field, JsonValue, model_validator

from short_drama.schemas.ai_config.management.runtime_profile import (
    ModelRuntimeHeaderRead,
    ModelRuntimeProfile,
)
from short_drama.schemas.base import Identifier, InputModel, NonnegativeVersion
from short_drama.schemas.canvas.document.canvas import validate_document_json
from short_drama.schemas.canvas.models.model_catalog import (
    CanvasModelChannelInput,
    validate_channels,
)

PREFERENCE_FIELDS = frozenset(
    """model imageModel videoModel textModel audioModel assistantModel audioVoice audioFormat
audioSpeed audioPitch audioVolume audioInstructions videoSeconds vquality videoGenerateAudio
videoWatermark videoArkPrivateAssetUpload quality size transparentBackground count
canvasImageCount taskWorkflowProvider wheelBehavior autoDownloadGeneratedMedia creation""".split()
)


class CanvasPromptPresetInput(InputModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    modes: list[Literal["text", "image", "video", "audio"]] = Field(min_length=1, max_length=4)


class CanvasImageDefaultsInput(InputModel):
    model: str | None = None
    ratio: str | None = None
    quality: str | None = None
    count: str | None = None
    transparent_background: str | None = Field(default=None, alias="transparentBackground")


class CanvasVideoDefaultsInput(InputModel):
    model: str | None = None
    ratio: str | None = None
    seconds: str | None = None
    video_quality: str | None = Field(default=None, alias="videoQuality")
    generate_audio: str | None = Field(default=None, alias="generateAudio")
    watermark: str | None = None
    ark_private_asset_upload: str | None = Field(default=None, alias="arkPrivateAssetUpload")


class CanvasCreationPreferencesInput(InputModel):
    image: CanvasImageDefaultsInput | None = None
    video: CanvasVideoDefaultsInput | None = None
    custom_presets: list[CanvasPromptPresetInput] | None = Field(
        default=None, alias="customPresets"
    )


class CanvasWorkspacePreferencesRequest(InputModel):
    expected_row_version: NonnegativeVersion
    preferences: dict[str, JsonValue]
    channels: list[CanvasModelChannelInput] | None = Field(None, max_length=128)

    @model_validator(mode="after")
    def validate_preferences(self):
        if self.preferences.keys() - PREFERENCE_FIELDS:
            raise ValueError("unsupported canvas model preference")
        validate_document_json(self.preferences)
        if len(json.dumps(self.preferences, ensure_ascii=False).encode()) > 65536:
            raise ValueError("canvas preferences exceed 64 KiB")
        if any(
            not isinstance(value, str)
            for key, value in self.preferences.items()
            if key != "creation"
        ):
            raise ValueError("canvas model preferences require string values")
        if "creation" in self.preferences:
            CanvasCreationPreferencesInput.model_validate(self.preferences["creation"])
        if self.preferences.get("wheelBehavior", "auto") not in {"auto", "zoom", "pan"}:
            raise ValueError("invalid canvas wheel behavior")
        if self.preferences.get("autoDownloadGeneratedMedia", "false") not in {"true", "false"}:
            raise ValueError("invalid canvas auto download preference")
        if self.channels is not None:
            validate_channels(self.channels)
        return self


class CanvasWorkspacePreferencesRead(InputModel):
    row_version: NonnegativeVersion
    preferences: dict[str, JsonValue]


class CanvasModelRead(InputModel):
    id: Identifier
    name: str
    model_key: str
    provider: str
    connection_id: Identifier
    connection_name: str
    service_type: Literal["text", "image", "video", "audio"]
    enabled: bool
    has_api_key: bool
    direct_generation: bool = False
    runtime_profile: ModelRuntimeProfile | None = None
    default_capability_config: dict[str, JsonValue] | None = None
    credential_source: Literal["manual", "beefapi"] = "manual"
    has_secret_key: bool = False
    headers: list[ModelRuntimeHeaderRead] = Field(default_factory=list)
    is_default: bool = False


class CanvasWorkspaceModelsRead(CanvasWorkspacePreferencesRead):
    models: list[CanvasModelRead] = Field(default_factory=list)
    channels: list[dict[str, JsonValue]] = Field(default_factory=list)
