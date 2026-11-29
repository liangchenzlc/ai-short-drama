from urllib.parse import urlsplit

from pydantic import SecretStr
from sqlalchemy import select

from short_drama.ai.adapters.model_protocols import PRESETS_BY_ID
from short_drama.core.exceptions import ConfigurationError, NotFound, WorkflowError
from short_drama.core.identity import require_actor
from short_drama.dao.base import BaseDAO
from short_drama.domain import AIProviderConnection
from short_drama.domain.ai_config.management.models import TEST_CONNECTION_PRESET
from short_drama.schemas.ai_config.management.models import ProviderConnectionRead
from short_drama.service.ai_config.management.runtime import (
    decrypt_runtime_credentials,
    encrypt_runtime_credentials,
)
from short_drama.service.base import utcnow


def provider_name(preset, base_url):
    registered = PRESETS_BY_ID.get(preset)
    if registered:
        return registered["label"]
    return (urlsplit(base_url).hostname or preset)[:120] if preset == "custom" else preset


def credential_fields(extended, advertised_headers=(), needs_secret=False):
    headers = extended["headers"]
    return {
        "has_secret_key": bool(extended["secretKey"]),
        "needs_secret_key": needs_secret or bool(extended["secretKey"]),
        "headers": [{"name": name, "has_value": bool(value)} for name, value in headers.items()]
        + [
            {"name": name, "has_value": False}
            for name in advertised_headers
            if name.lower() not in {key.lower() for key in headers}
        ],
    }


def read_connection(connection):
    return ProviderConnectionRead.model_validate(
        {
            "id": connection.id,
            "preset_key": connection.preset_key,
            "display_name": connection.display_name,
            "base_url": connection.base_url,
            "row_version": connection.row_version,
            "has_api_key": connection.has_api_key,
            **(connection.credential_fields or {}),
        }
    )


class ConnectionStore:
    def __init__(self, configurations):
        self.configurations = configurations
        self.session = configurations.session
        self.dao = BaseDAO(self.session, AIProviderConnection)

    def list_owned(self, *, lock=False):
        owner = require_actor(self.session).user_id
        statement = (
            select(AIProviderConnection)
            .where(
                AIProviderConnection.owner_user_id == owner,
                AIProviderConnection.preset_key != TEST_CONNECTION_PRESET,
            )
            .order_by(AIProviderConnection.display_name, AIProviderConnection.id)
        )
        return list(self.session.scalars(statement.with_for_update() if lock else statement))

    def get(self, identifier, *, lock=False):
        connection = self.configurations._require(AIProviderConnection, identifier, for_update=lock)
        if connection.preset_key == TEST_CONNECTION_PRESET:
            raise NotFound("供应商连接不存在")
        return connection

    def create(self, preset, name, address, values, *, header_names=(), needs_secret=False):
        fields = self.changes(None, values, header_names=header_names, needs_secret=needs_secret)
        return self.dao.create(
            {
                "owner_user_id": require_actor(self.session).user_id,
                "preset_key": preset,
                "display_name": name or provider_name(preset, address),
                "base_url": address,
                **fields,
            }
        )

    def changes(self, connection, values, *, header_names=(), needs_secret=False):
        changes = {}
        if "apikey" in values:
            proposed = values["apikey"]
            value = proposed.get_secret_value() if proposed else ""
            previous = connection.api_key_cipher if connection else None
            old = ""
            if previous and value:
                cipher = self.configurations._key_cipher()
                try:
                    old = cipher.decrypt(previous)
                except ValueError:
                    pass  # Explicit replacement repairs a broken envelope.
            if (value and value != old) or (not value and previous):
                changes["api_key_cipher"] = self.configurations._encrypt_key(proposed)
        if "secret_key" in values or "headers" in values or header_names or needs_secret:
            changes.update(self._extension_changes(connection, values, header_names, needs_secret))
        return changes

    def _extension_changes(self, connection, values, header_names, needs_secret):
        cipher = (
            self.configurations._key_cipher
            if (
                (connection and connection.extra_credentials_cipher)
                or values.get("secret_key")
                or values.get("headers")
            )
            else lambda: None
        )
        from types import SimpleNamespace

        stored = SimpleNamespace(
            runtime_credentials_cipher=connection.extra_credentials_cipher if connection else None
        )
        if "secret_key" in values and values.get("headers") == []:
            # All extension fields were replaced, so a corrupt old envelope is irrelevant.
            previous = {"secretKey": "", "headers": {}}
        else:
            previous = decrypt_runtime_credentials(stored, cipher())
        secret = values.get("secret_key")
        updated = {
            "secretKey": (secret.get_secret_value() if secret else "")
            if "secret_key" in values
            else previous["secretKey"],
            "headers": previous["headers"],
        }
        if values.get("headers") is not None:
            old = {key.lower(): value for key, value in previous["headers"].items()}
            updated["headers"] = {
                item["name"]: item["value"].get_secret_value() or old.get(item["name"].lower(), "")
                for item in values["headers"]
            }
        metadata = (connection.credential_fields or {}) if connection else {}
        if "headers" not in values:
            header_names = tuple(header_names) + tuple(
                item["name"] for item in metadata.get("headers", ()) if not item["has_value"]
            )
        fields = {
            "credential_fields": credential_fields(
                updated,
                header_names,
                needs_secret
                or ("secret_key" not in values and metadata.get("needs_secret_key", False)),
            )
        }
        if updated != previous or (stored.runtime_credentials_cipher and not any(updated.values())):
            try:
                fields["extra_credentials_cipher"] = encrypt_runtime_credentials(
                    updated["secretKey"], updated["headers"], cipher()
                )
            except ValueError:
                raise WorkflowError(
                    "model_runtime_credentials_invalid", "模型请求头超出限制", 422
                ) from None
        return fields

    def update(self, connection, changes):
        if changes := {
            name: value for name, value in changes.items() if getattr(connection, name) != value
        }:
            self.dao.update(
                connection,
                {**changes, "row_version": connection.row_version + 1, "updated_at": utcnow()},
            )
        return changes.keys()

    def api_key(self, connection):
        try:
            if connection.api_key_cipher:
                return SecretStr(
                    self.configurations._key_cipher().decrypt(connection.api_key_cipher)
                )
        except ValueError:
            raise ConfigurationError("Stored API key cannot be decrypted") from None
        return None
