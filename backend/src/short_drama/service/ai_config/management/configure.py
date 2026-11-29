import hashlib
import json

from pydantic import SecretStr
from sqlalchemy import select

from short_drama.ai.adapters.model_protocols import PRESETS_BY_ID, configured_profile
from short_drama.core.exceptions import Conflict, NotFound
from short_drama.core.identity import require_actor
from short_drama.domain import AIConfigReceipt, AIModelConfig
from short_drama.schemas.ai_config.management.models import ConfigureModelsRead
from short_drama.service.ai_config.discovery.catalog import normalize_base_url
from short_drama.service.ai_config.management.connections import read_connection
from short_drama.utils.snowflake import next_id


def request_json(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=lambda secret: (
            secret.get_secret_value() if isinstance(secret, SecretStr) else str(secret)
        ),
    ).encode("utf-8")


def commit_once(service, operation, key, request, change, *, sensitive=True):
    with service._transaction():
        session = service.session
        owner = require_actor(session).user_id
        service.dao.lock_owner(owner)
        fingerprint = (
            service._key_cipher().request_fingerprint(f"model-config:{operation}:v1", request)
            if sensitive
            else hashlib.sha256(request).hexdigest()
        )
        previous = session.scalar(
            select(AIConfigReceipt)
            .where(
                AIConfigReceipt.owner_user_id == owner,
                AIConfigReceipt.operation == operation,
                AIConfigReceipt.request_key == key,
            )
            .with_for_update()
        )
        if previous:
            if previous.request_hash != fingerprint:
                raise Conflict("相同请求标识不能提交不同内容")
            return previous.result
        result = change()
        session.add(
            AIConfigReceipt(
                id=next_id(),
                owner_user_id=owner,
                operation=operation,
                request_key=key,
                request_hash=fingerprint,
                result=result,
            )
        )
        return result


def model_identity(kind, key, profile):
    return kind, key, (profile or {}).get("protocol", "auto")


def configure_models(service, payload, key):
    with_values = payload.model_dump(exclude_unset=True)
    draft = payload.connection
    sensitive = any(
        secret and secret.get_secret_value() for secret in (draft.apikey, draft.secret_key)
    ) or any(header.value.get_secret_value() for header in draft.headers or ())
    return commit_once(
        service,
        "configure",
        key,
        request_json(with_values),
        lambda: _apply(service, payload),
        sensitive=sensitive,
    )


def _apply(service, payload):
    draft = payload.connection
    values = draft.model_dump(exclude_unset=True)
    if draft.id is None:
        if draft.preset_key != "custom" and draft.preset_key not in PRESETS_BY_ID:
            raise NotFound("供应商预设不存在")
        connection = service.connections.create(
            draft.preset_key,
            (draft.display_name or "").strip(),
            normalize_base_url(draft.base_url),
            values,
        )
        existing = {}
    else:
        connection = service.connections.get(draft.id, lock=True)
        if connection.row_version != draft.row_version:
            raise Conflict("供应商配置已更新，请重新打开表单")
        existing = {
            row.id: row
            for row in service.session.scalars(
                select(AIModelConfig)
                .where(
                    AIModelConfig.connection_id == connection.id,
                    AIModelConfig.is_deleted == 0,
                )
                .order_by(AIModelConfig.id)
                .with_for_update()
            )
        }
    plans = _models(payload.models, existing)
    rotating = draft.id is not None and service._rotate_connection(
        connection,
        service._connection_changes(connection, values),
        skip={row.id for row, _ in plans if row},
    )
    saved = [
        service._patch_model(row, values, force=rotating)
        if row
        else service._create_model(connection, values)
        for row, values in plans
    ]
    return ConfigureModelsRead.model_validate(
        {
            "connection": read_connection(connection),
            "models": saved,
        }
    ).model_dump(mode="json")


def _models(models, existing):
    edited = [model.id for model in models if model.id is not None]
    if len(edited) != len(set(edited)):
        raise Conflict("同一模型不能重复编辑")
    used = {
        model_identity(row.service_type, row.model_key, row.runtime_profile)
        for identifier, row in existing.items()
        if identifier not in edited
    }
    result = []
    for draft in models:
        row = existing.get(draft.id)
        if draft.id is not None and (row is None or row.service_type != draft.service_type):
            raise NotFound("型号不属于此供应商或类型")
        if row is not None and row.row_version != draft.row_version:
            raise Conflict("模型已更新，请重新打开表单")
        supplied = (
            draft.runtime_profile.model_dump(mode="json", exclude_none=True)
            if draft.runtime_profile
            else None
        )
        previous = supplied if supplied is not None else row.runtime_profile if row else None
        profile = configured_profile(draft.interface_type, draft.service_type, previous)
        key = draft.model_key.strip()
        identity = model_identity(draft.service_type, key, profile)
        unchanged = row is not None and identity == model_identity(
            row.service_type, row.model_key, row.runtime_profile
        )
        if identity in used and not unchanged:
            raise Conflict("该供应商中已配置此请求模型")
        used.add(identity)
        data = {"name": draft.name, "model_key": key, "runtime_profile": profile}
        if row is None:
            data["service_type"] = draft.service_type
        result.append((row, data))
    return result
