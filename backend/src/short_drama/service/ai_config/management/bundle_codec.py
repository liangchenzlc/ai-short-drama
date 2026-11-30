"""Versioned, offline model-bundle exchange; never accept executable settings."""

import base64
import json
import os
from pathlib import Path
from threading import BoundedSemaphore

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from short_drama.ai.adapters.model_protocols import PRESETS_BY_ID, configured_profile
from short_drama.core.exceptions import GenerationRequestError, WorkflowError
from short_drama.schemas.ai_config.management.runtime_profile import ModelRuntimeProfile
from short_drama.schemas.canvas.models.model_catalog import (
    CanvasChannelHeader,
    validate_channel_headers,
)
from short_drama.service.ai_config.discovery.catalog import normalize_base_url
from short_drama.service.ai_config.management.configure import model_identity, request_json

SCHEMA = json.loads(
    (
        Path(__file__).parents[3]
        / "schemas"
        / "ai_config"
        / "management"
        / "model-bundle-v1.schema.json"
    ).read_bytes()
)
BASE = {"format": "ai-short-drama.model-config", "version": 1}
SUITE = "argon2id-v19-aes256gcm-v1"
AAD = b"ai-short-drama.model-config|1|encrypted|argon2id-v19-aes256gcm-v1"
FILE_LIMIT = 6 * 1024 * 1024
PAYLOAD_LIMIT = 4 * 1024 * 1024
_KDF_SLOTS = BoundedSemaphore(2)
_PUBLIC_DEFAULTS = frozenset(
    {
        "temperature",
        "top_p",
        "top_k",
        "max_tokens",
        "max_completion_tokens",
        "seed",
        "stream",
        "frequency_penalty",
        "presence_penalty",
        "n",
        "duration",
        "fps",
        "steps",
        "cfg_scale",
        "guidance_scale",
        "width",
        "height",
        "thinking",
        "speed",
    }
)
_PUBLIC_LABELS = frozenset(
    {"size", "quality", "aspect_ratio", "resolution", "response_format", "format"}
)


def invalid(field):
    return WorkflowError("model_bundle_invalid", f"配置包字段不符合规范：{field}", 422)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError


def _parse(content):
    try:
        return json.loads(
            content.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant
        )
    except (UnicodeError, ValueError, RecursionError):
        raise invalid("JSON") from None


def _validate(data, definition):
    validator = Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": f"#/$defs/{definition}"})
    try:
        error = next(validator.iter_errors(data), None)
    except RecursionError:
        raise invalid("JSON") from None
    if error:
        path = ".".join(
            str(part)
            for part in error.absolute_path
            if isinstance(part, int)
            or part
            in {
                "providers",
                "models",
                "preset",
                "name",
                "baseUrl",
                "type",
                "protocol",
                "settings",
                "encryption",
            }
        )
        raise invalid(path or definition)


def _encryptor(passphrase, salt):
    if not _KDF_SLOTS.acquire(blocking=False):
        raise WorkflowError("model_bundle_busy", "配置包处理繁忙，请稍后重试", 429)
    try:
        key = hash_secret_raw(
            passphrase.encode("utf-8"), salt, 3, 65536, 4, 32, Type.ID, version=19
        )
        return AESGCM(key)
    finally:
        _KDF_SLOTS.release()


def unpack(content, passphrase):
    if len(content) > FILE_LIMIT:
        raise invalid("文件大小（最多 6 MiB）")
    document = _parse(content)
    if not isinstance(document, dict) or type(document.get("version")) is not int:
        raise invalid("version")
    if document.get("mode") == "template":
        if len(content) > PAYLOAD_LIMIT:
            raise invalid("模板大小（最多 4 MiB）")
        _validate(document, "Template")
        return "template", validate_providers(document["providers"])
    _validate(document, "Encrypted")
    if not passphrase:
        raise WorkflowError("model_bundle_passphrase_required", "输入此配置包的口令", 422)
    envelope = document["encryption"]
    try:
        salt, nonce, cipher = (
            base64.b64decode(envelope[field], validate=True)
            for field in ("salt", "nonce", "ciphertext")
        )
        if len(salt) != 16 or len(nonce) != 12 or not 17 <= len(cipher) <= PAYLOAD_LIMIT + 16:
            raise ValueError
        plaintext = _encryptor(passphrase, salt).decrypt(nonce, cipher, AAD)
    except (ValueError, InvalidTag):
        raise WorkflowError("model_bundle_decryption_failed", "口令错误或文件已损坏", 422) from None
    data = _parse(plaintext)
    _validate(data, "DecryptedPayload")
    return "encrypted", validate_providers(data["providers"])


def pack(providers, mode, passphrase):
    root = {"providers": providers}
    document = {**BASE, "mode": mode}
    if mode == "template":
        document.update(root)
        _validate(document, "Template")
        if len(result := request_json(document)) > PAYLOAD_LIMIT:
            raise invalid("模板大小（最多 4 MiB）")
        return result
    if not any(provider.get("credentials") for provider in providers):
        raise WorkflowError(
            "model_bundle_no_credentials", "所选模型没有可分享的密钥，请导出不含密钥的配置", 422
        )
    _validate(root, "DecryptedPayload")
    plaintext = request_json(root)
    if len(plaintext) > PAYLOAD_LIMIT:
        raise invalid("配置大小（最多 4 MiB）")
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext = _encryptor(passphrase, salt).encrypt(nonce, plaintext, AAD)
    document["encryption"] = {
        "suite": SUITE,
        **{
            field: base64.b64encode(value).decode("ascii")
            for field, value in (("salt", salt), ("nonce", nonce), ("ciphertext", ciphertext))
        },
    }
    return request_json(document)


def portable_profile(protocol, kind, settings):
    field = "protocol"
    try:
        if protocol == "auto":
            raise ValueError
        profile = configured_profile(protocol, kind, {**settings, "protocol": protocol})
        field = "settings"
        # Only options with defined public semantics may travel in a bundle.
        if any(
            profile.get(key)
            for key in (
                "reference_asset_origin",
                "logical_capability_spec",
                "logical_capability_profiles",
            )
        ):
            raise ValueError
        for key, value in (profile.get("default_options") or {}).items():
            if key in _PUBLIC_DEFAULTS and type(value) in {bool, int, float}:
                continue
            if protocol == "midjourney-image" and key == "speed" and value in ("fast", "relax"):
                continue
            if (
                key in _PUBLIC_LABELS
                and isinstance(value, str)
                and len(value) <= 32
                and value.replace("-", "").replace(":", "").replace("_", "").isalnum()
            ):
                continue
            raise ValueError
        for section, options in (profile.get("capability_config") or {}).items():
            if section != kind or not isinstance(options, dict) or not _public_capability(options):
                raise ValueError
        workflow = profile.get("runninghub_workflow")
        if protocol.startswith("runninghub-workflow-"):
            if (
                not workflow
                or not (workflow.get("workflow_id") or workflow.get("webapp_id"))
                or workflow.get("workflow_json")
            ):
                raise ValueError
            for item in workflow.get("fields", []):
                for key in ("value", "fieldValue", "field_value", "options", "min", "max", "step"):
                    if not _public_value(item.get(key)):
                        raise ValueError
        return ModelRuntimeProfile.model_validate(profile).model_dump(
            mode="json", exclude_none=True, by_alias=True
        )
    except (ValidationError, ValueError, GenerationRequestError):
        raise invalid(field) from None


def _public_value(value):
    if isinstance(value, list):
        return all(not isinstance(item, list) and _public_value(item) for item in value)
    return (
        value is None
        or type(value) in {int, float, bool}
        or (
            isinstance(value, str)
            and len(value) <= 128
            and all(c.isalnum() or c in "-_ :,." for c in value)
        )
    )


def _public_capability(options):
    for key, value in options.items():
        if key == "references" and isinstance(value, dict):
            if not all(
                (
                    name.startswith(("min", "max"))
                    or name.endswith("Supported")
                    or name == "promptMaxChars"
                )
                and type(item) in {int, float, bool}
                for name, item in value.items()
            ):
                return False
        elif key not in {
            "streaming",
            "thinking",
            "durationSupported",
            "aspectRatios",
            "resolutions",
            "sizes",
            "durations",
            "qualities",
        } or not _public_value(value):
            return False
    return True


def validate_providers(providers):
    if sum(len(connection["models"]) for connection in providers) > 2000:
        raise invalid("模型数量（最多 2000 个）")
    result = []
    for index, connection in enumerate(providers):
        prefix = f"providers.{index}"
        preset = connection["preset"]
        if preset != "custom" and preset not in PRESETS_BY_ID:
            raise invalid(f"{prefix}.preset")
        base = normalize_base_url(connection["baseUrl"])
        declared = connection.get("headerNames", [])
        secrets = connection.get("credentials", {})
        try:
            header_list = [
                CanvasChannelHeader(name=name, value=value)
                for name, value in secrets.get("headers", {}).items()
            ]
            validate_channel_headers(header_list)
            validate_channel_headers(
                [CanvasChannelHeader(name=name, value="") for name in declared]
            )
            for name in ("apiKey", "secretKey"):
                if len(secrets.get(name, "").encode("utf-8")) > 16384:
                    raise ValueError
        except (ValueError, ValidationError):
            raise invalid(f"{prefix}.credentials") from None
        models, seen = [], set()
        for serial, item in enumerate(connection["models"]):
            try:
                profile = portable_profile(item["protocol"], item["type"], item.get("settings", {}))
            except WorkflowError as error:
                field = error.message.rsplit("：", 1)[-1]
                raise invalid(f"{prefix}.models.{serial}.{field}") from None
            model = {
                **item,
                "requestModel": item["requestModel"].strip(),
                "displayName": item["displayName"].strip(),
                "profile": profile,
            }
            identity = (
                *model_identity(model["type"], model["requestModel"], profile),
                model["displayName"],
                request_json(profile),
            )
            if identity not in seen:
                models.append(model)
                seen.add(identity)
        result.append({**connection, "baseUrl": base, "models": models})
    return result
