"""Seed generation and adapter fixtures directly; production settings use the batch API."""

from copy import deepcopy
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AfterValidator, Field, SecretStr, model_validator

from short_drama.ai.adapters.model_protocols import PRESETS_BY_ID, interface_profile
from short_drama.ai.types import GenerationError
from short_drama.core.exceptions import Conflict, GenerationRequestError
from short_drama.core.identity import require_actor
from short_drama.schemas.ai_config.management.models import RuntimeSecret
from short_drama.schemas.ai_config.management.runtime_profile import ModelRuntimeProfile
from short_drama.schemas.base import Identifier, InputModel, nonblank
from short_drama.schemas.canvas.models.model_catalog import (
    CanvasChannelHeader,
    validate_channel_headers,
)
from short_drama.service.ai_config.management.models import AIModelConfigService


class AIModelConfigCreate(InputModel):
    service_type: Literal["text", "image", "video", "audio"]
    name: Annotated[str, Field(max_length=120)] = ""
    model_key: Annotated[str, Field(max_length=255), AfterValidator(nonblank)]
    provider: Annotated[str, Field(max_length=120), AfterValidator(nonblank)]
    base_url: Annotated[str, Field(max_length=2048)] = ""
    apikey: SecretStr | None = None
    enabled: Literal[0, 1] = 1
    runtime_profile: ModelRuntimeProfile | None = None
    interface_type: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    secret_key: RuntimeSecret = None
    headers: list[CanvasChannelHeader] | None = None

    @model_validator(mode="after")
    def validate_runtime_secrets(self):
        self.name = self.name.strip() or self.model_key
        if self.headers is not None:
            validate_channel_headers(self.headers)
        return self


class AIModelConfigUpdate(InputModel):
    name: Annotated[str, Field(max_length=120)] = None
    model_key: Annotated[str, Field(max_length=255), AfterValidator(nonblank)] = None
    provider: Annotated[str, Field(max_length=120), AfterValidator(nonblank)] = None
    base_url: Annotated[str, Field(max_length=2048)] = None
    apikey: SecretStr | None = None
    enabled: Literal[0, 1] = None
    row_version: Identifier
    runtime_profile: ModelRuntimeProfile | None = None
    interface_type: Annotated[str, Field(min_length=1, max_length=120)] = None
    secret_key: RuntimeSecret = None
    headers: list[CanvasChannelHeader] | None = None

    @model_validator(mode="after")
    def validate_runtime_secrets(self):
        if self.headers is not None:
            validate_channel_headers(self.headers)
        return self


class ModelConfigFixture(AIModelConfigService):
    create_schema = AIModelConfigCreate
    update_schema = AIModelConfigUpdate

    def _runtime_values(self, values, entity=None):
        if "interface_type" in values:
            selected = values.pop("interface_type")
            if selected is not None:
                kind = values.get("service_type") or entity.service_type
                try:
                    profile = interface_profile(selected, kind)
                except GenerationError as error:
                    raise GenerationRequestError(error.code) from None
                values["runtime_profile"] = {
                    **deepcopy(
                        values.get("runtime_profile")
                        or (entity.runtime_profile if entity else None)
                        or {}
                    ),
                    **profile,
                }
        if "runtime_profile" in values and values["runtime_profile"] is not None:
            values["runtime_profile"] = ModelRuntimeProfile.model_validate(
                values["runtime_profile"]
            ).model_dump(mode="json", exclude_none=True)
        return values

    def create(self, payload):
        values = self._runtime_values(self._payload(self.create_schema, payload))
        with self._transaction():
            connection = self.connections.create(
                values.pop("provider"),
                None,
                values.pop("base_url", ""),
                self._take_credentials(values),
            )
            return self._read(self._create_model(connection, values))

    def update(self, identifier, payload):
        values = self._payload(self.update_schema, payload)
        expected = values.pop("row_version")
        with self._transaction():
            self.dao.lock_owner(require_actor(self.session).user_id)
            entity = self._active(identifier)
            if entity.row_version != expected:
                raise Conflict("Model configuration version is stale")
            values = self._runtime_values(values, entity)
            connection_values = {
                key: values.pop(key) for key in ("base_url", "provider") if key in values
            }
            connection_values.update(self._take_credentials(values))
            changes = self.connections.changes(entity.connection, connection_values)
            if "base_url" in connection_values:
                changes["base_url"] = connection_values["base_url"]
            if "provider" in connection_values:
                changes["preset_key"] = connection_values["provider"]
            rotated = self._rotate_connection(entity.connection, changes, skip={entity.id})
            return self._read(self._patch_model(entity, values, force=rotated))


MODEL_ROOT = "/api/v1/ai-model-configs"


def seed_http_model(client, *, json, headers):
    provider = json.get("provider", "custom")
    preset = PRESETS_BY_ID.get(provider.lower())
    model = {
        key: json[key] for key in ("service_type", "model_key", "runtime_profile") if key in json
    }
    model["name"] = json.get("name") or json["model_key"]
    model["interface_type"] = json.get("interface_type") or (json.get("runtime_profile") or {}).get(
        "protocol", "auto"
    )
    connection = {
        "preset_key": preset["id"] if preset else "custom",
        "base_url": json.get("base_url")
        or (preset or {}).get("base_url", "https://fixture.invalid/v1"),
    }
    if not preset:
        connection["display_name"] = provider
    connection.update(
        {key: json[key] for key in ("apikey", "secret_key", "headers") if key in json}
    )
    response = client.post(
        f"{MODEL_ROOT}/configure",
        json={"connection": connection, "models": [model]},
        headers=headers,
    )
    if response.status_code != 200:
        return response
    return client.get(f"{MODEL_ROOT}/{response.json()['models'][0]['id']}")


def edit_http_model(client, path, *, json):
    current = client.get(path)
    if current.status_code != 200:
        return current
    item = current.json()
    connection = {key: item["connection"][key] for key in ("id", "row_version")}
    connection.update(
        {key: json[key] for key in ("base_url", "apikey", "secret_key", "headers") if key in json}
    )
    model = {key: item[key] for key in ("id", "name", "model_key", "service_type")}
    model.update(
        {
            key: json[key]
            for key in ("row_version", "name", "model_key", "runtime_profile")
            if key in json
        }
    )
    profile = model.get("runtime_profile", item.get("runtime_profile")) or {}
    model["interface_type"] = json.get("interface_type") or profile.get("protocol", "auto")
    response = client.post(
        f"{MODEL_ROOT}/configure",
        json={"connection": connection, "models": [model]},
        headers={"Idempotency-Key": uuid4().hex},
    )
    return client.get(path) if response.status_code == 200 else response
