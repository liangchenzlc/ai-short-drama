"""显式私人模型测试使用真实异步执行器，不伪造连接成功。"""

import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace

from sqlalchemy.orm import Session

from short_drama.ai import GenerationError, select_adapter
from short_drama.ai.adapters.constants import ADAPTER_TYPES
from short_drama.ai.adapters.runninghub.adapters import RUNNINGHUB_ADAPTERS
from short_drama.ai.model_identity import model_credential_identity
from short_drama.core.config import Settings
from short_drama.core.exceptions import (
    ConfigurationError,
    GenerationRequestError,
    NotFound,
    WorkflowError,
)
from short_drama.dao.canvas.models.model_test import CanvasModelTestDAO
from short_drama.domain import AIModelConfig, AsyncTask
from short_drama.domain.ai_config.management.models import TEST_CONNECTION_PRESET
from short_drama.schemas.canvas.generation.tasks.task_runtime import CanvasRuntimeTaskCreate
from short_drama.schemas.canvas.models.model_test import CanvasModelTestCreate
from short_drama.service.ai_config.discovery.catalog import normalize_base_url
from short_drama.service.base import BaseService
from short_drama.service.canvas.document.audit import iso
from short_drama.service.canvas.generation.credential_freeze import freeze_canvas_credentials
from short_drama.service.canvas.generation.generation_inputs import (
    generation_payload,
    normalize_video_request,
)
from short_drama.service.canvas.generation.generation_parameters import frozen_canvas_parameters
from short_drama.service.canvas.generation.tasks.task_state import canvas_task_stage
from short_drama.service.canvas.generation.video.video_admission import VIDEO_ADAPTERS
from short_drama.service.canvas.models.model_catalog import (
    CanvasModelCatalogService,
    protocol_adapter,
)
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.admission.task_policy import resume_action, safe_error


class CanvasModelTestService(BaseService):
    model = AsyncTask

    def __init__(self, session: Session, settings: Settings) -> None:
        super().__init__(session)
        self.generation = AIGenerationService(session, settings)
        self.catalog = CanvasModelCatalogService(session, settings=settings)
        self.tests = CanvasModelTestDAO(session)

    def _hash(self, payload: CanvasModelTestCreate) -> str:
        body = payload.model_dump(mode="json", by_alias=True)
        if payload.config_id is not None:
            return self.generation._hash("saved", body, "canvas.model-test")
        channel = body["channel"]
        for name, alias in (("api_key", "apiKey"), ("secret_key", "secretKey")):
            value = getattr(payload.channel, name)
            channel[alias] = value.get_secret_value() if value else None
        channel["headers"] = [
            {"name": item.name, "value": item.value.get_secret_value()}
            for item in payload.channel.headers
        ]
        return self.generation._hash(payload.mode, body, "canvas.model-test")

    def _draft_locked(self, payload: CanvasModelTestCreate) -> tuple[AIModelConfig, str, dict]:
        if payload.config_id is not None:
            saved = self._require(AIModelConfig, payload.config_id, for_update=False)
            saved = self.generation._config(saved.service_type, saved.id)
            return self._saved_host_test_locked(saved)
        channel = payload.channel
        if channel.source_key.startswith("host-"):
            identifier = channel.source_key.removeprefix("host-")
            config = self.generation._config(payload.mode, identifier)
            if config.model_key != payload.model:
                raise NotFound("本人模型配置不存在")
            source_url = f"/api/v1/canvas-runtime/ai/models/{identifier}"
            if channel.base_url != source_url and normalize_base_url(
                channel.base_url
            ) != normalize_base_url(config.base_url):
                raise WorkflowError(
                    "canvas_model_test_address_changed", "宿主模型地址已改变，请重新读取配置", 409
                )
            return self._saved_host_test_locked(config)
        else:
            if channel.credential_ref:
                raise WorkflowError(
                    "canvas_model_legacy_credential_reference",
                    "旧渠道凭据引用已停用，请使用宿主 AI 配置中的模型身份",
                    409,
                )
            previous = {}
        sanitized, secret = self.catalog._channel(channel, previous)
        if not secret["apiKey"]:
            raise WorkflowError("canvas_model_test_credential_required", "请先填写 API Key", 422)
        profile = next(
            item for item in sanitized["modelProfiles"] if item["model"] == payload.model
        )
        expected = protocol_adapter(sanitized, profile)
        if ADAPTER_TYPES.get(expected) != payload.mode:
            raise WorkflowError(
                "canvas_generation_protocol_unsupported",
                "该渠道协议尚未接通，未发送供应商请求",
                422,
            )
        config = self.catalog._create_channel_model(
            sanitized, profile, secret, preset=TEST_CONNECTION_PRESET
        )
        snapshot = {
            key: getattr(config, key)
            for key in ("base_url", "model_key", "service_type", "capability_cache")
        }
        snapshot["credential_identity"] = model_credential_identity(config)
        try:
            adapter = select_adapter(snapshot)
        except GenerationError as error:
            raise GenerationRequestError(error.code) from None
        if adapter != expected:
            raise WorkflowError(
                "canvas_generation_protocol_unsupported", "渠道协议与模型能力不一致", 422
            )
        return config, adapter, secret

    def _saved_host_test_locked(self, saved):
        """宿主测试冻结已保存配置，不采用浏览器声明的协议、能力或密钥。"""
        from short_drama.ai.adapters.audio.voice_design import VOLC_VOICE_DESIGN_INTERFACE
        from short_drama.service.ai_config.management.runtime import (
            PROTOCOL_ADAPTERS,
            decrypt_runtime_credentials,
            refresh_runtime_model,
        )

        if (saved.runtime_profile or {}).get("protocol") == VOLC_VOICE_DESIGN_INTERFACE:
            raise GenerationRequestError("unsupported_voice_design")
        binding = self.catalog.catalog_dao.binding(saved.id)
        channel_key = binding.channel_key if binding else f"host-{saved.id}"
        derived = SimpleNamespace(
            **{
                key: deepcopy(getattr(saved, key))
                for key in (
                    "base_url",
                    "model_key",
                    "service_type",
                    "capability_cache",
                    "runtime_profile",
                    "apikey",
                    "runtime_credentials_cipher",
                )
            }
        )
        try:
            refresh_runtime_model(derived, channel_key)
        except GenerationError as error:
            raise GenerationRequestError(error.code) from None
        snapshot = {
            key: getattr(derived, key)
            for key in ("base_url", "model_key", "service_type", "capability_cache")
        }
        snapshot["credential_identity"] = model_credential_identity(saved)
        try:
            adapter = select_adapter(snapshot)
        except GenerationError as error:
            raise GenerationRequestError(error.code) from None
        runtime = saved.runtime_profile or {}
        protocol = runtime.get("protocol")
        if protocol in {None, "auto"}:
            protocol = next(
                (key for key, value in PROTOCOL_ADAPTERS.items() if value == adapter), None
            )
        if protocol is None:
            raise WorkflowError(
                "canvas_generation_protocol_unsupported", "该模型测试协议尚未接通", 422
            )
        secret = self.catalog.runtime_credentials_locked(saved.id, adapter)
        if secret is None:
            try:
                cipher = self.catalog.configs._key_cipher()
                secret = {
                    "apiKey": cipher.decrypt(saved.apikey) if saved.apikey else "",
                    **decrypt_runtime_credentials(saved, cipher),
                }
            except ValueError:
                raise ConfigurationError("本人模型凭据无法解密") from None
        profile = {
            "model": saved.model_key,
            "displayName": saved.name,
            "capability": saved.service_type,
            "protocol": protocol,
        }
        for public, key in (
            ("capabilityConfig", "capability_config"),
            ("defaultOptions", "default_options"),
            ("logicalCapabilitySpec", "logical_capability_spec"),
            ("logicalCapabilityProfiles", "logical_capability_profiles"),
            ("videoCapabilitiesVersion", "video_capabilities_version"),
        ):
            if runtime.get(key) is not None:
                profile[public] = deepcopy(runtime[key])
        channel = {
            "id": channel_key,
            "baseUrl": saved.base_url,
            "enabled": True,
            "apiFormat": (
                "claude"
                if adapter == "claude_messages.v1"
                else "gemini"
                if adapter in {"gemini_images.v1", "gemini_generate_content.v1"}
                else "openai"
            ),
        }
        test = self.catalog._create_channel_model(
            channel, profile, secret, preset=TEST_CONNECTION_PRESET
        )
        if adapter in RUNNINGHUB_ADAPTERS:
            test.runtime_profile = deepcopy(saved.runtime_profile)
            refresh_runtime_model(test, channel_key)
        self.session.flush()
        return test, adapter, secret

    def create(self, payload: CanvasModelTestCreate, key: str) -> tuple[dict, bool]:
        if key != payload.client_operation_id:
            raise WorkflowError("canvas_operation_key_mismatch", "测试操作身份与请求键不一致", 422)
        key = "canvas-model-test:" + hashlib.sha256(key.encode()).hexdigest()
        digest = self._hash(payload)
        with self._transaction():
            existing = self.generation._existing(key, digest)
            if existing:
                return self._project_locked(int(existing[0]["generation_id"])), False
            config, adapter, secret = self._draft_locked(payload)
            mode = config.service_type
            prompt = payload.prompt
            if payload.config_id is not None and "prompt" not in payload.model_fields_set:
                prompt = {
                    "text": "请回复：连接成功",
                    "image": "A small white ceramic cup on a wooden table",
                    "video": "A small white ceramic cup on a wooden table, slow camera movement",
                    "audio": "你好，欢迎使用创作工作台。",
                }[mode]
            self.session.flush()
            canvas_request = CanvasRuntimeTaskCreate.model_validate(
                {
                    "projectId": "model-connection-test",
                    "type": f"canvas_{mode}",
                    "operation": "text_to_video" if mode == "video" else mode,
                    "prompt": prompt,
                    "logicalModelId": str(config.id),
                    "input": {
                        "mode": mode,
                        "prompt": prompt,
                        "config": payload.config,
                        "textOptions": payload.text_options.model_dump(by_alias=True),
                        "metadata": {
                            "nodeId": "model-connection-test",
                            "clientOperationId": payload.client_operation_id,
                        },
                    },
                }
            )
            if adapter in VIDEO_ADAPTERS:
                canvas_request = normalize_video_request(canvas_request, config.capability_cache)
            request = generation_payload(
                canvas_request, self.catalog.actor_id, adapter, config.capability_cache
            )
            request.pop("project_id", None)

            def freeze(prepared):
                prepared["source"] = {
                    "scene": "canvas_model_test",
                    "channel_key": payload.channel.source_key
                    if payload.channel
                    else f"host-{payload.config_id}",
                }
                prepared["canvas_request"] = canvas_request.model_dump(mode="json", by_alias=True)
                if adapter in RUNNINGHUB_ADAPTERS:
                    from short_drama.service.canvas.generation.runninghub import (
                        runninghub_admission,
                    )

                    runninghub_admission.freeze_runninghub_request(
                        self.generation, prepared, config, secret, None
                    )
                    return prepared
                parameters = frozen_canvas_parameters(canvas_request, adapter)
                if parameters is not None:
                    prepared["canvas_parameters"] = parameters
                return prepared

            summary, fresh = self.generation.create_locked(
                mode, request, key, request_hash=digest, prepare_transform=freeze
            )
            record = self.generation.record_dao.for_task(int(summary["generation_id"]))[0]
            record.config_snapshot = {**record.config_snapshot, "canvas_model_test": True}
            freeze_canvas_credentials(record, secret, self.catalog.configs._key_cipher())
            # The frozen call owns its encrypted credential; test-only configs do not
            # become selectable defaults or appear in the normal model library.
            config.is_deleted, config.enabled = 1, 0
            self.session.flush()
            return self._project_locked(int(summary["generation_id"])), fresh

    def _project_locked(self, identifier: int) -> dict:
        task = self._require(AsyncTask, identifier, for_update=False)
        records = self.generation.record_dao.for_task(task.id)
        if (
            task.initiated_by != self.catalog.actor_id
            or task.scope_user_id != self.catalog.actor_id
            or task.project_id is not None
            or not records
            or (records[0].request_data.get("source") or {}).get("scene") != "canvas_model_test"
            or records[0].config_snapshot.get("canvas_model_test") is not True
        ):
            raise NotFound("本人模型测试不存在")
        error = safe_error(task.error)
        result = None
        if task.status == "succeeded":
            result = {"mode": task.service_type}
            if task.service_type == "text":
                result["text"] = records[-1].text_content or ""
            else:
                rows = self.tests.media([record.id for record in records])
                media = []
                grouped = {"image": [], "video": [], "audio": []}
                for asset, file in rows:
                    item = {
                        "outputIndex": asset.output_index,
                        "dataUrl": f"/api/v1/canvas-runtime/resources/{file.id}/file",
                        "url": f"/api/v1/canvas-runtime/resources/{file.id}/file",
                        "storageKey": f"resource:{file.id}",
                        "bytes": file.byte_size,
                        "mimeType": file.format_code,
                    }
                    for name, value in (
                        ("width", file.width),
                        ("height", file.height),
                        ("durationMs", file.duration_ms),
                    ):
                        if value is not None:
                            item[name] = value
                    media.append(item)
                    grouped[asset.media_type].append(item)
                if records[-1].adapter in RUNNINGHUB_ADAPTERS:
                    for kind, items in grouped.items():
                        if items:
                            result["images" if kind == "image" else kind] = (
                                items if kind == "image" else items[-1]
                            )
                    result["mode"] = (
                        "audio" if grouped["audio"] else "video" if grouped["video"] else "image"
                    )
                elif task.service_type == "image":
                    result["images"] = media
                elif media:
                    result[task.service_type] = media[0]
        return {
            "id": str(task.id),
            "status": task.status,
            "result": deepcopy(result),
            "error": error["message"] if error else None,
            "errorCode": error["code"] if error else None,
            "canCancel": task.status in {"queued", "running"} and not task.cancel_requested,
        }

    def runtime_locked(self, identifier: int) -> dict:
        """原任务中心投影；不创建画布或把测试媒体发布给项目成员。"""
        projected = self._project_locked(identifier)
        task = self._require(AsyncTask, identifier, for_update=False)
        records = self.generation.record_dao.for_task(task.id)
        first, latest = records[0], records[-1]
        request = first.request_data["canvas_request"]
        input_value = deepcopy(request["input"])
        input_value["metadata"] = {
            "source": "model-connection-test",
            "clientOperationId": input_value["metadata"]["clientOperationId"],
        }
        stage = canvas_task_stage(task, latest)
        result = projected["result"]
        value = {
            "id": str(task.id),
            "type": request["type"],
            "operation": request["operation"],
            "status": task.status,
            "progress": 100 if task.status == "succeeded" else 0,
            "stage": stage,
            "prompt": request["prompt"],
            "provider": first.config_snapshot.get("provider"),
            "model": first.config_snapshot.get("model_key"),
            "clientOperationId": input_value["metadata"]["clientOperationId"],
            "clientContext": {"source": "model-connection-test"},
            "inputJson": json.dumps(input_value, ensure_ascii=False, separators=(",", ":")),
            "resultState": "READY" if result is not None else "NOT_AVAILABLE",
            "outputs": [],
            "error": projected["error"],
            "errorCode": projected["errorCode"],
            "providerRequestId": latest.provider_task_id,
            "canRetry": False,
            "canResume": bool(resume_action(task, latest)),
            "canCancel": projected["canCancel"],
            "attempts": len(records),
            "createdAt": iso(task.created_at),
            "updatedAt": iso(task.updated_at),
            "startedAt": iso(task.started_at) if task.started_at else None,
            "completedAt": iso(task.finished_at) if task.finished_at else None,
        }
        if result is not None:
            value["resultJson"] = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            if task.service_type == "text":
                value["textDraft"] = result["text"]
            else:
                media = [
                    (kind, item)
                    for kind in ("image", "video", "audio")
                    for item in (
                        result.get("images", [])
                        if kind == "image"
                        else [result[kind]]
                        if kind in result
                        else []
                    )
                ]
                value["outputs"] = [
                    {"outputIndex": item["outputIndex"], "mediaType": kind} for kind, item in media
                ]
                if media and result["mode"] in {"image", "video"}:
                    preview = next(item for kind, item in media if kind == result["mode"])
                    value.update(previewUrl=preview["url"], previewKind=result["mode"])
        return value

    def detail(self, identifier: int) -> dict:
        with self._transaction(read_only=True):
            return self._project_locked(identifier)

    def cancel(self, identifier: int) -> dict:
        self.detail(identifier)
        self.generation.cancel(identifier)
        return self.detail(identifier)
