"""Encrypted model settings with optimistic versions and atomic default switching."""

from datetime import datetime

from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from short_drama.ai.adapters.audio.voice_design import VOLC_VOICE_DESIGN_INTERFACE
from short_drama.ai.adapters.model_protocols import (
    interface_options,
    provider_model_url,
    public_interface_type,
)
from short_drama.ai.model_identity import model_credential_identity
from short_drama.core.config import Settings
from short_drama.core.crypto import KeyCipher
from short_drama.core.exceptions import (
    BusinessError,
    ConfigurationError,
    Conflict,
    NotFound,
    WorkflowError,
)
from short_drama.dao.ai_config.management.models import AIModelConfigDAO
from short_drama.domain import AIModelConfig, CanvasChannelModel
from short_drama.schemas.ai_config.management.models import AIModelConfigRead
from short_drama.schemas.base import parse_identifier
from short_drama.service.ai_config.management.connections import ConnectionStore, read_connection
from short_drama.service.base import BaseService, utcnow


class _RetryDefault(Exception):
    pass


class AIModelConfigService(BaseService):
    model = AIModelConfig
    read_schema = AIModelConfigRead

    def __init__(self, session, cipher=None, settings=None):
        super().__init__(session)
        self.cipher = cipher
        self.settings = settings
        self.dao = AIModelConfigDAO(session)
        self.connections = ConnectionStore(self)

    def _key_cipher(self):
        if self.cipher is None:
            try:
                key = (self.settings or Settings()).encryption_key
                self.cipher = KeyCipher(key.get_secret_value() if key else None)
            except ValueError:
                raise ConfigurationError("API key encryption is not configured correctly") from None
        return self.cipher

    def _encrypt_key(self, secret):
        if secret is None or not secret.get_secret_value():
            return None
        envelope = self._key_cipher().encrypt(secret.get_secret_value())
        if len(envelope.encode("utf-8")) > 65535:
            raise BusinessError("Encrypted API key is too long")
        return envelope

    def _read(self, entity):
        connection = read_connection(entity.connection)
        return self.read_schema.model_validate(
            {
                **{
                    name: getattr(entity, name)
                    for name in self.dao.fields
                    if name in self.read_schema.model_fields
                },
                "provider": entity.provider,
                "base_url": entity.base_url,
                "connection": connection,
                "has_api_key": connection.has_api_key,
                "has_secret_key": connection.has_secret_key,
                "headers": connection.headers,
                "interface_type": public_interface_type(
                    (entity.runtime_profile or {}).get("protocol", "auto"), entity.service_type
                ),
            }
        )

    def _active(self, identifier):
        entity = self._get_locked(identifier)
        if entity.is_deleted:
            raise NotFound("Model configuration does not exist")
        return entity

    @staticmethod
    def _take_credentials(values):
        return {
            key: values.pop(key) for key in ("apikey", "secret_key", "headers") if key in values
        }

    def _create_model(self, connection, values):
        entity = self.dao.create(
            self._creation_audit(
                {
                    "owner_user_id": connection.owner_user_id,
                    "connection_id": connection.id,
                    **values,
                }
            )
        )
        entity.connection = connection
        return entity

    def counts(self):
        with self._transaction(read_only=True):
            return dict(
                self.session.execute(
                    select(self.model.service_type, func.count())
                    .where(self.model.is_deleted == 0)
                    .group_by(self.model.service_type)
                ).all()
            )

    def list_connections(self):
        with self._transaction(read_only=True):
            return [read_connection(connection) for connection in self.connections.list_owned()]

    def connection_key_for_discovery(self, identifier, base_url, kind):
        from short_drama.service.ai_config.discovery.catalog import (
            ModelDiscoveryError,
            normalize_base_url,
        )

        with self._transaction(read_only=True):
            connection = self.connections.get(identifier)
            if not connection.has_api_key:
                return None
            allowed = provider_model_url(connection.preset_key, connection.base_url, kind)
            if not allowed or normalize_base_url(allowed) != base_url:
                raise ModelDiscoveryError("key_address_changed", 400)
            return self.connections.api_key(connection)

    def _connection_changes(self, connection, values):
        from short_drama.service.ai_config.discovery.catalog import normalize_base_url

        credentials = self._take_credentials(values)
        changes = {}
        if "display_name" in values:
            name = (values["display_name"] or "").strip()
            if not name:
                raise BusinessError("供应商名称不能为空")
            changes["display_name"] = name
        if "base_url" in values:
            base = normalize_base_url(values["base_url"])
            if base != connection.base_url:
                metadata = connection.credential_fields or {}
                stored_headers = {
                    header["name"].lower()
                    for header in metadata.get("headers", ())
                    if header["has_value"]
                }
                headers = credentials.get("headers")
                if (
                    (connection.has_api_key and "apikey" not in credentials)
                    or (metadata.get("has_secret_key") and "secret_key" not in credentials)
                    or (stored_headers and headers is None)
                    or any(
                        header["name"].lower() in stored_headers
                        and not header["value"].get_secret_value()
                        for header in headers or ()
                    )
                ):
                    raise WorkflowError(
                        "connection_credentials_required",
                        "修改请求地址时，请重新填写或明确清除原有鉴权信息",
                        422,
                    )
            changes["base_url"] = base
        return {**changes, **self.connections.changes(connection, credentials)}

    def _rotate_connection(self, connection, changes, *, skip=()):
        changed = self.connections.update(connection, changes)
        if not {
            "base_url",
            "api_key_cipher",
            "extra_credentials_cipher",
            "preset_key",
        }.intersection(changed):
            return False
        statement = (
            select(self.model)
            .where(
                self.model.owner_user_id == connection.owner_user_id,
                self.model.connection_id == connection.id,
            )
            .order_by(self.model.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        for model in self.session.scalars(statement):
            if model.id not in skip:
                self._versioned_update(
                    model, {"capability_cache": None}, model.row_version, force=True
                )
        return True

    def options(self, service_type):
        return interface_options(service_type)

    def get(self, identifier):
        identifier = parse_identifier(identifier)
        with self._transaction():
            entity = self._require(self.model, identifier, for_update=False)
            if entity.is_deleted:
                raise NotFound("Model configuration does not exist")
            return self._read(entity)

    def list(self, offset=0, limit=20, filters=None):
        return super().list(offset, limit, {**(filters or {}), "is_deleted": 0})

    def key_for_discovery(self, identifier, base_url):
        from short_drama.service.ai_config.discovery.catalog import (
            ModelDiscoveryError,
            normalize_base_url,
        )

        with self._transaction():
            entity = self._require(self.model, parse_identifier(identifier), for_update=False)
            if entity.is_deleted:
                raise NotFound("Model configuration does not exist")
            if not entity.apikey:
                return None
            if normalize_base_url(entity.base_url) != base_url:
                raise ModelDiscoveryError("key_address_changed", 400)
            try:
                return (
                    SecretStr(self._key_cipher().decrypt(entity.apikey)) if entity.apikey else None
                )
            except ValueError:
                raise ConfigurationError("Stored API key cannot be decrypted") from None

    def capabilities(self, identifier):
        from short_drama.ai import GenerationError, capabilities
        from short_drama.service.ai_config.management.runtime import (
            resolved_runtime_capability_cache,
        )

        with self._transaction():
            entity = self._require(self.model, identifier, for_update=False)
            if entity.is_deleted:
                raise NotFound("Model configuration does not exist")
            snapshot = {
                key: getattr(entity, key)
                for key in ("base_url", "model_key", "service_type", "capability_cache")
            }
            snapshot["credential_identity"] = model_credential_identity(entity)
            if entity.runtime_profile is not None:
                binding = self.session.scalar(
                    select(CanvasChannelModel).where(
                        CanvasChannelModel.model_config_id == entity.id
                    )
                )
                try:
                    snapshot["capability_cache"] = resolved_runtime_capability_cache(
                        entity, binding.channel_key if binding else ""
                    )
                except GenerationError:
                    return capabilities({})
            return capabilities(snapshot)

    def _versioned_update(self, entity, values, expected_version, *, force=False):
        if entity.row_version != expected_version:
            raise Conflict("Model configuration version is stale")
        changes = {key: value for key, value in values.items() if getattr(entity, key) != value}
        if not changes and not force:
            return entity
        if expected_version == 2**64 - 1:
            raise Conflict("Model configuration version is exhausted")
        changes.update(
            row_version=expected_version + 1,
            updated_at=max(utcnow(), entity.created_at or datetime.min),
            updated_by=None,
        )
        result = self.session.execute(
            update(self.model)
            .where(self.model.id == entity.id, self.model.row_version == expected_version)
            .values(**changes)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise Conflict("Model configuration version is stale")
        self.session.refresh(entity)
        return entity

    def _patch_model(self, entity, values, *, force=False):
        if "name" in values:
            values["name"] = values["name"].strip() or values.get("model_key", entity.model_key)
        profile = values.get("runtime_profile", entity.runtime_profile) or {}
        if values.get("enabled") == 0 or profile.get("protocol") == VOLC_VOICE_DESIGN_INTERFACE:
            values["is_default"] = 0
        if force or any(
            key in values and values[key] != getattr(entity, key)
            for key in ("runtime_profile", "model_key")
        ):
            values["capability_cache"] = None
        return self._versioned_update(entity, values, entity.row_version, force=force)

    def set_enabled(self, identifier, enabled, row_version):
        with self._transaction():
            entity = self._active(identifier)
            if entity.row_version != row_version:
                raise Conflict("Model configuration version is stale")
            if enabled and not entity.enabled and self._missing_credentials(entity):
                raise BusinessError("请先补齐此模型所需凭据")
            return self._read(self._patch_model(entity, {"enabled": enabled}))

    @staticmethod
    def _missing_credentials(entity):
        connection = read_connection(entity.connection)
        return (
            (connection.preset_key != "custom" and not connection.has_api_key)
            or (connection.needs_secret_key and not connection.has_secret_key)
            or any(not header.has_value for header in connection.headers)
        )

    def delete(self, identifier, row_version):
        """Soft-delete a configuration using the caller's last observed version."""
        expected = parse_identifier(row_version)
        with self._transaction():
            entity = self._active(identifier)
            self._versioned_update(entity, {"is_deleted": 1, "is_default": 0}, expected)

    def set_default(self, identifier, row_version):
        """Switch within one service type; retry the complete transaction up to three times."""
        identifier, expected = parse_identifier(identifier), parse_identifier(row_version)
        for attempt in range(3):
            try:
                with self._transaction():
                    try:
                        service_type = self.session.scalar(
                            select(self.model.service_type).where(self.model.id == identifier)
                        )
                        rows = list(
                            self.session.scalars(
                                select(self.model)
                                .where(self.model.service_type == service_type)
                                .order_by(self.model.id)
                                .with_for_update()
                                .execution_options(populate_existing=True)
                            )
                        )
                        entity = next((row for row in rows if row.id == identifier), None)
                        if entity is None or entity.is_deleted:
                            raise NotFound("Model configuration does not exist")
                        if entity.row_version != expected:
                            raise Conflict("Model configuration version is stale")
                        if not entity.enabled:
                            raise BusinessError("Disabled model cannot be the default")
                        if (entity.runtime_profile or {}).get(
                            "protocol"
                        ) == VOLC_VOICE_DESIGN_INTERFACE:
                            raise BusinessError("音色设计模型不能设为默认配音模型")
                        for row in rows:
                            if row.id != identifier and row.is_default:
                                self._versioned_update(row, {"is_default": 0}, row.row_version)
                        return self._read(
                            self._versioned_update(entity, {"is_default": 1}, expected)
                        )
                    except IntegrityError as error:
                        if getattr(error.orig, "args", (None,))[0] != 1062:
                            raise
                        raise _RetryDefault from None
                    except OperationalError as error:
                        if getattr(error.orig, "args", (None,))[0] not in (1205, 1213, 3572):
                            raise
                        raise _RetryDefault from None
            except _RetryDefault:
                if attempt == 2:
                    raise Conflict("Concurrent default switch; retry the operation") from None
