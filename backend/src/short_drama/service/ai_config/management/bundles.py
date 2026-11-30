import hashlib
from collections import defaultdict
from types import SimpleNamespace

from pydantic import SecretStr
from sqlalchemy import select

from short_drama.ai.adapters.catalog import select_adapter
from short_drama.ai.adapters.model_protocols import (
    INTERFACE_BY_ID,
    INTERFACES,
    PRESETS_BY_ID,
    provider_model_url,
)
from short_drama.ai.model_identity import model_credential_identity
from short_drama.ai.types import GenerationError
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.domain import AIModelConfig
from short_drama.service.ai_config.management.bundle_codec import (
    invalid,
    pack,
    portable_profile,
    unpack,
)
from short_drama.service.ai_config.management.configure import (
    commit_once,
    model_identity,
    request_json,
)
from short_drama.service.ai_config.management.connections import provider_name, read_connection
from short_drama.service.ai_config.management.runtime import decrypt_runtime_credentials


def _preset(connection):
    return connection.preset_key if connection.preset_key in PRESETS_BY_ID else "custom"


def _export_protocol(row):
    protocol = (row.runtime_profile or {}).get("protocol", "auto")
    if protocol != "auto":
        return protocol
    adapter = select_adapter(
        {
            "base_url": row.base_url,
            "model_key": row.model_key,
            "service_type": row.service_type,
            "capability_cache": row.capability_cache,
            "credential_identity": model_credential_identity(row),
        }
    )
    return next(
        (
            item.id
            for item in INTERFACES
            if item.adapter_id == adapter and item.kind == row.service_type
        ),
        protocol,
    )


def _portable_settings(row, protocol):
    runtime = row.runtime_profile or {}
    settings = {key: value for key, value in runtime.items() if key not in {"protocol", "version"}}
    if runtime.get("protocol") == "auto" and settings.get("api_format") == "auto":
        settings.pop("api_format")
    profile = portable_profile(protocol, row.service_type, settings)
    return {key: value for key, value in profile.items() if key not in {"protocol", "version"}}


def _exported_model(row):
    try:
        protocol = _export_protocol(row)
        settings = _portable_settings(row, protocol)
    except (GenerationError, WorkflowError):
        raise WorkflowError(
            "model_bundle_not_portable", f"「{row.name}」没有可移植的接口或公开运行参数", 422
        ) from None
    return {
        "type": row.service_type,
        "displayName": row.name,
        "requestModel": row.model_key,
        "protocol": protocol,
        "settings": settings,
    }


def export_models(service, payload):
    ids = set(payload.modelIds)
    providers = {}
    with service._transaction(read_only=True):
        rows = list(
            service.session.scalars(
                select(AIModelConfig)
                .where(
                    AIModelConfig.id.in_(sorted(ids)),
                    AIModelConfig.is_deleted == 0,
                )
                .order_by(AIModelConfig.id)
            )
        )
        if len(rows) != len(ids):
            raise NotFound("选中的模型已删除或不属于当前用户")
        for row in rows:
            if row.connection_id not in providers:
                providers[row.connection_id] = _exported_connection(
                    service, row.connection, payload.mode
                )
            providers[row.connection_id]["models"].append(_exported_model(row))
    return pack(
        list(providers.values()),
        payload.mode,
        payload.passphrase.get_secret_value() if payload.passphrase else None,
    )


def _exported_connection(service, connection, mode):
    read = read_connection(connection)
    bundle = {
        "preset": _preset(connection),
        "name": read.display_name,
        "baseUrl": read.base_url,
        "models": [],
    }
    if read.headers:
        bundle["headerNames"] = [header.name for header in read.headers]
    if read.needs_secret_key:
        bundle["needsSecretKey"] = True
    if mode == "encrypted":
        key = service.connections.api_key(connection)
        # Only the authenticated file may contain the decrypted extension values.
        extension = SimpleNamespace(runtime_credentials_cipher=connection.extra_credentials_cipher)
        fields = decrypt_runtime_credentials(
            extension, service._key_cipher() if connection.extra_credentials_cipher else None
        )
        values = {
            "apiKey": key.get_secret_value() if key else "",
            "secretKey": fields["secretKey"],
            "headers": {name: value for name, value in fields["headers"].items() if value},
        }
        if any(values.values()):
            bundle["credentials"] = {name: value for name, value in values.items() if value}
    return bundle


def preview_models(service, content, passphrase):
    mode, providers = unpack(content, passphrase)
    with service._transaction(read_only=True):
        result, _ = _preview(service, mode, providers, content)
        return result


def _preview(service, mode, providers, content, *, lock=False):
    connections = service.connections.list_owned(lock=lock)
    matches = [_candidates(provider, connections) for provider in providers]
    active = {item.id for candidates in matches for item in candidates}
    by_connection = defaultdict(list)
    if active:
        statement = (
            select(AIModelConfig)
            .where(AIModelConfig.connection_id.in_(sorted(active)), AIModelConfig.is_deleted == 0)
            .order_by(AIModelConfig.id)
        )
        for row in service.session.scalars(statement.with_for_update() if lock else statement):
            by_connection[row.connection_id].append(row)
    state = [
        (
            str(connection.id),
            str(connection.row_version),
            [(str(row.id), str(row.row_version)) for row in by_connection[connection.id]],
        )
        for connection in connections
        if connection.id in active
    ]
    token = hashlib.sha256(hashlib.sha256(content).digest() + request_json(state)).hexdigest()
    return {
        "preview": token,
        "mode": mode,
        "providers": [
            _provider_preview(index, provider, matches[index], by_connection)
            for index, provider in enumerate(providers)
        ],
    }, matches


def _candidates(provider, connections):
    name = provider.get("name", "").strip().casefold()
    return [
        item
        for item in connections
        if (
            _preset(item) == provider["preset"]
            and item.base_url == provider["baseUrl"]
            and (not name or item.display_name.strip().casefold() == name)
        )
    ]


def _model_match(model, rows):
    identity = model_identity(model["type"], model["requestModel"], model["profile"])
    model_options = {
        key: value for key, value in model["profile"].items() if key not in {"protocol", "version"}
    }
    matched = False
    for row in rows:
        if (row.service_type, row.model_key) != identity[:2]:
            continue
        try:
            if _export_protocol(row) != identity[2]:
                continue
            matched = True
            if (
                row.name == model["displayName"]
                and _portable_settings(row, identity[2]) == model_options
            ):
                return "skip"
        except (GenerationError, WorkflowError):
            continue
    return "conflict" if matched else None


def _provider_preview(index, provider, candidates, by_connection):
    return {
        "index": index,
        "preset": provider["preset"],
        "name": provider.get("name") or provider_name(provider["preset"], provider["baseUrl"]),
        "baseUrl": provider["baseUrl"],
        "hasBundledKey": bool(provider.get("credentials", {}).get("apiKey")),
        "needsSecretKey": provider.get("needsSecretKey", False),
        "headerNames": provider.get("headerNames", []),
        "candidates": [
            read_connection(connection).model_dump(mode="json") for connection in candidates
        ],
        "models": [
            {
                "index": serial,
                **{key: model[key] for key in ("type", "displayName", "requestModel", "protocol")},
                "baseUrl": provider_model_url(
                    provider["preset"], provider["baseUrl"], model["type"]
                ),
                "matches": {
                    str(connection.id): match
                    for connection in candidates
                    if (match := _model_match(model, by_connection[connection.id]))
                },
            }
            for serial, model in enumerate(provider["models"])
        ],
    }


def import_models(service, content, passphrase, payload, key):
    material = hashlib.sha256(content).digest() + request_json(
        [passphrase, payload.model_dump(exclude_unset=True)]
    )

    def apply():
        mode, providers = unpack(content, passphrase)
        preview, candidates = _preview(service, mode, providers, content, lock=True)
        if preview["preview"] != payload.preview:
            raise Conflict("本地连接或型号已更新，请重新预览再导入")
        choices = {item.index: item for item in payload.choices}
        if len(choices) != len(payload.choices) or set(choices) != set(range(len(providers))):
            raise invalid("导入选择")
        result = {"model_ids": [], "pending": 0, "skipped": 0}
        created_targets = set()
        for index, provider in enumerate(providers):
            choice = choices[index]
            _import_provider(service, provider, candidates[index], choice, result, created_targets)
        return result

    return commit_once(service, "import", key, material, apply)


def _selected_model_indices(choice, total):
    filtered = set(choice.excluded)
    if any(not 0 <= index < total for index in filtered | set(choice.variants)):
        raise invalid("型号选择")
    return [index for index in range(total) if index not in filtered]


def _import_provider(service, provider, candidates, choice, result, created_targets):
    models = provider["models"]
    selected = [] if choice.action == "skip" else _selected_model_indices(choice, len(models))
    result["skipped"] += len(models) - len(selected)
    if not selected:
        return
    if choice.action == "link":
        connection = next((item for item in candidates if item.id == choice.connectionId), None)
        if connection is None:
            raise Conflict("选择的本地连接与配置包不匹配")
        _fill_empty_connection(service, connection, choice)
        rows = list(
            service.session.scalars(
                select(AIModelConfig)
                .where(
                    AIModelConfig.connection_id == connection.id,
                    AIModelConfig.is_deleted == 0,
                )
                .with_for_update()
            )
        )
    else:
        name = (
            choice.name
            or provider.get("name")
            or provider_name(provider["preset"], provider["baseUrl"])
        ).strip()
        identity = (provider["preset"], provider["baseUrl"], name.casefold())
        if (
            not name
            or identity in created_targets
            or any(
                connection.display_name.casefold() == name.casefold() for connection in candidates
            )
        ):
            raise Conflict("为独立连接填写不同的供应商名称")
        created_targets.add(identity)
        connection = service.connections.create(
            provider["preset"],
            name,
            provider["baseUrl"],
            _credentials(choice, provider.get("credentials", {})),
            header_names=provider.get("headerNames", []),
            needs_secret=provider.get("needsSecretKey", False),
        )
        rows = []
    read = read_connection(connection)
    for index in selected:
        _import_model(
            service, connection, read, models[index], choice.variants.get(index), rows, result
        )


def _credentials(choice, bundled):
    values = {}
    for key, field in (("apiKey", "apikey"), ("secretKey", "secret_key")):
        supplied = getattr(choice, key)
        if supplied:
            values[field] = supplied
        elif bundled.get(key):
            values[field] = SecretStr(bundled[key])
    headers = choice.headers
    if headers is not None:
        values["headers"] = [header.model_dump() for header in headers]
    elif bundled.get("headers"):
        values["headers"] = [
            {"name": key, "value": SecretStr(value)} for key, value in bundled["headers"].items()
        ]
    return values


def _fill_empty_connection(service, connection, choice):
    explicit = _credentials(choice, {})
    if not explicit:
        return
    if connection.has_api_key or connection.extra_credentials_cipher:
        raise Conflict("已有连接包含凭据，导入不能替换它们")
    service._rotate_connection(connection, service.connections.changes(connection, explicit))


def _import_model(service, connection, read, model, variant, rows, result):
    match = _model_match(model, rows)
    if match == "skip" or (match == "conflict" and not variant):
        result["skipped"] += 1
        return
    name = variant.strip() if variant else model["displayName"]
    if not name or (variant and any(row.name.casefold() == name.casefold() for row in rows)):
        raise Conflict("给独立模型填写不同的显示名")
    interface = INTERFACE_BY_ID.get(model["protocol"])
    need_second = read.needs_secret_key or (interface is not None and interface.requires_secret_key)
    ready = (
        read.has_api_key
        and (not need_second or read.has_secret_key)
        and all(header.has_value for header in read.headers)
    )
    row = service._create_model(
        connection,
        {
            "name": name,
            "model_key": model["requestModel"],
            "service_type": model["type"],
            "runtime_profile": model["profile"],
            "enabled": int(ready),
        },
    )
    rows.append(row)
    result["model_ids"].append(str(row.id))
    result["pending"] += int(not ready)
