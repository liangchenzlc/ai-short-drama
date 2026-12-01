"""画布任务准入、本人任务投影及恢复；复用现有异步生成执行器。"""

from __future__ import annotations

import json
from copy import deepcopy

from sqlalchemy.orm import Session

from short_drama.ai import GenerationError, select_adapter
from short_drama.ai.adapters.fal_topaz import FAL_TOPAZ_ADAPTERS
from short_drama.ai.adapters.runninghub.adapters import RUNNINGHUB_ADAPTERS
from short_drama.ai.adapters.tools.adapters import validate_canvas_tool_reply
from short_drama.ai.adapters.video.ark_video import ark_draft_final_resolutions
from short_drama.ai.adapters.video.config import ARK_VIDEO, is_seedance_25
from short_drama.ai.model_identity import model_credential_identity
from short_drama.core.exceptions import (
    BusinessError,
    Conflict,
    GenerationRequestError,
    NotFound,
    WorkflowError,
)
from short_drama.dao.canvas.generation.generation import CanvasGenerationDAO
from short_drama.dao.canvas.generation.text.text import CanvasTextDAO
from short_drama.dao.canvas.models.model_test import CanvasModelTestDAO
from short_drama.db.access.policies.canvas_tool_run_access import require_approved_tool_submission
from short_drama.db.scope.resource_scope import scope_of
from short_drama.domain import AsyncTask, CanvasTaskBinding, CanvasToolSubmission, ProjectCanvas
from short_drama.schemas.canvas.document.canvas import CanvasDocument
from short_drama.schemas.canvas.generation.generation import CanvasTaskRegistration
from short_drama.schemas.canvas.generation.tasks.task_runtime import CanvasRuntimeTaskCreate
from short_drama.service.base import BaseService
from short_drama.service.canvas.document.audit import iso
from short_drama.service.canvas.document.canvas import CanvasService
from short_drama.service.canvas.document.document import (
    RESOURCE_KEY,
    content_hash,
    resource_identifier,
)
from short_drama.service.canvas.generation.credential_freeze import freeze_canvas_credentials
from short_drama.service.canvas.generation.generation_inputs import (
    frozen_canvas_parameters,
    generation_payload,
    normalize_video_request,
)
from short_drama.service.canvas.generation.home_skill import apply_home_skill
from short_drama.service.canvas.generation.tasks.task import CanvasTaskService
from short_drama.service.canvas.generation.tasks.task_state import canvas_task_stage
from short_drama.service.canvas.generation.text.text_admission import freeze_text_references
from short_drama.service.canvas.generation.video.video_admission import (
    VIDEO_ADAPTERS,
    freeze_video_references,
)
from short_drama.service.canvas.models.model_test import CanvasModelTestService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.admission.task_policy import (
    can_retry,
    resume_action,
    safe_error,
)


class CanvasGenerationService(BaseService):
    model = CanvasTaskBinding

    def __init__(self, session: Session, settings) -> None:
        super().__init__(session)
        self.canvases = CanvasService(session)
        self.generation = AIGenerationService(session, settings)
        self.tasks = CanvasTaskService(session)
        self.runtime = CanvasGenerationDAO(session)
        self.model_tests = CanvasModelTestService(session, settings)

    def _canvas(self, source_key: str) -> ProjectCanvas:
        canvas = self.runtime.canvas(source_key)
        if canvas is None:
            raise NotFound("活动画布不存在或无权访问")
        return self.canvases.require_canvas(canvas.project_id, canvas.id, lock=True)

    def _owned(self, identifier: int) -> tuple[ProjectCanvas, AsyncTask, CanvasTaskBinding]:
        binding = self.runtime.binding(identifier, self.canvases.actor_id)
        if binding is None:
            raise NotFound("本人画布任务不存在")
        canvas = self.canvases.require_canvas(binding.project_id, binding.canvas_id, lock=True)
        task = self.tasks.tasks.task(identifier)
        if task is None or task.initiated_by != self.canvases.actor_id:
            raise NotFound("本人画布任务不存在")
        return canvas, task, binding

    def create(self, payload: CanvasRuntimeTaskCreate, key: str | None = None) -> tuple[dict, bool]:
        payload = CanvasRuntimeTaskCreate.model_validate(payload.model_dump(by_alias=True))
        tool = payload.input.agent_requests
        if (
            payload.operation == "storyboard"
            or tool is not None
            and tool.canonical.tools[0].function.name != "optimize_prompt"
        ):
            raise WorkflowError(
                "canvas_tool_approval_required", "审美阶段需要持久化的执行批准回执", 409
            )
        with self._transaction(lock_request_project=False):
            return self.create_locked(payload, key)

    def create_locked(
        self,
        payload: CanvasRuntimeTaskCreate,
        key: str | None = None,
        *,
        tool_submission: CanvasToolSubmission | None = None,
        assistant_managed: bool = False,
    ) -> tuple[dict, bool]:
        if not self.session.in_transaction():
            raise BusinessError("Canvas admission requires an active transaction")
        payload = CanvasRuntimeTaskCreate.model_validate(payload.model_dump(by_alias=True))
        metadata = payload.input.metadata
        tool = payload.input.agent_requests
        if (
            payload.operation == "storyboard"
            or tool is not None
            and tool.canonical.tools[0].function.name != "optimize_prompt"
        ):
            if tool_submission is None:
                raise WorkflowError(
                    "canvas_tool_approval_required", "审美阶段需要持久化的执行批准回执", 409
                )
            require_approved_tool_submission(self.session, payload, tool_submission)
        if key is not None and key != metadata.client_operation_id:
            raise WorkflowError("canvas_operation_key_mismatch", "请求键与画布操作身份不同", 422)
        key = "canvas-task:" + content_hash(metadata.client_operation_id)
        original = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
        digest = self.generation._hash(payload.input.mode, original, "canvas.create")
        canvas = self._canvas(payload.project_id)
        existing = self.generation._existing(key, digest)
        if existing:
            canvas, task, binding = self._owned(int(existing[0]["generation_id"]))
            return self._project(canvas, task, binding), False
        document = self.canvases._document(canvas, private=True, lock=True)
        source_key = metadata.source_node_id or metadata.node_id
        source = next((node for node in document["nodes"] if node["id"] == source_key), None)
        target = next((node for node in document["nodes"] if node["id"] == metadata.node_id), None)
        if source is None or target is None:
            raise WorkflowError(
                "canvas_generation_source_not_saved", "请先保存生成来源、目标节点与连线", 409
            )
        self._validate_emotion_original(metadata.model_extra or {}, canvas)
        old_task_id = metadata.retry_of
        storyboard_source = None
        if payload.operation == "storyboard":
            from short_drama.service.canvas.document.storyboard.storyboard import (
                check_storyboard_context,
                storyboard_snapshot,
            )

            storyboard_source = storyboard_snapshot(document, metadata.node_id)
            check_storyboard_context(
                payload.model_dump(mode="json", by_alias=True, exclude_none=True), storyboard_source
            )
        if old_task_id is not None:
            retry_binding = self.runtime.binding(old_task_id, self.canvases.actor_id)
            if retry_binding is None:
                raise NotFound("本人画布任务不存在")
            if (
                retry_binding.canvas_id != canvas.id
                or retry_binding.project_id != canvas.project_id
                or retry_binding.node_key != metadata.node_id
            ):
                raise WorkflowError("canvas_task_retry_not_allowed", "该任务不能安全重试", 409)
            old_canvas, old_task, old_binding = self._owned(old_task_id)
            records = self.runtime.records(old_task.id)
            if (
                old_canvas.id != canvas.id
                or old_binding.node_key != metadata.node_id
                or not records
                or records[0].config_snapshot.get("agent_managed")
                or not can_retry(old_task, records[-1])
            ):
                raise WorkflowError("canvas_task_retry_not_allowed", "该任务不能安全重试", 409)
        from short_drama.service.canvas.models.model_catalog import CanvasModelCatalogService

        catalog = CanvasModelCatalogService(self.session, settings=self.generation.settings)
        catalog.catalog_dao.catalog(catalog.actor_id, lock=True)
        config = self.generation._config(payload.input.mode, payload.logical_model_id)
        if catalog.refresh_runtime_model_locked(config):
            self.session.flush()
        try:
            adapter = select_adapter(
                {
                    "service_type": config.service_type,
                    "provider": config.provider,
                    "base_url": config.base_url,
                    "model_key": config.model_key,
                    "capability_cache": config.capability_cache,
                    "credential_identity": model_credential_identity(config),
                }
            )
        except GenerationError as error:
            raise GenerationRequestError(error.code) from None
        secret = catalog.runtime_credentials_locked(config.id, adapter)
        draft_provider_id = None
        if payload.operation == "draft_to_final":
            draft_provider_id = self._draft_provider_id(canvas, payload, config, adapter, source)
        upscale_key = None
        if payload.operation == "upscale":
            inputs = payload.input
            if (
                FAL_TOPAZ_ADAPTERS.get(adapter) != inputs.mode
                or source_key == metadata.node_id
                or source["type"] != inputs.mode
                or target["type"] != inputs.mode
                or inputs.reference_images
                or inputs.reference_videos
                or inputs.reference_audios
                or inputs.mask
                or inputs.execution
                or inputs.agent_requests
                or inputs.capability_options
                or payload.provider
            ):
                raise GenerationRequestError("unsupported_parameters")
            upscale_key = (source.get("metadata") or {}).get("storageKey")
            if not isinstance(upscale_key, str) or not RESOURCE_KEY.fullmatch(upscale_key):
                raise WorkflowError("canvas_reference_not_saved", "请先保存要超分的原素材", 422)
            if not self.generation.settings.provider_references_enabled:
                raise WorkflowError(
                    "reference_media_requires_url", "请先配置供应商可访问的 HTTPS 素材地址", 422
                )
        if tool is None and payload.operation not in {"upscale", "draft_to_final"}:
            payload = apply_home_skill(self.session, self.canvases.actor_id, payload, source)
        if adapter in VIDEO_ADAPTERS:
            payload = normalize_video_request(payload, config.capability_cache)
        frozen_request = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
        request = generation_payload(payload, canvas.project_id, adapter, config.capability_cache)

        def freeze(prepared: dict) -> dict:
            prepared["canvas_request"] = deepcopy(frozen_request)
            prepared["source"] = {
                "scene": "canvas_tool" if tool is not None else "canvas_node",
                "project_id": str(canvas.project_id),
                "canvas_id": str(canvas.id),
                "node_key": metadata.node_id,
                "source_node_key": source_key,
                "context_hash": content_hash(source),
            }
            prepared["source_snapshot"] = (
                {"context_hash": content_hash(source)}
                if assistant_managed
                else {"source_node": deepcopy(source)}
            )
            if storyboard_source is not None:
                prepared["canvas_storyboard_source"] = deepcopy(storyboard_source)
            if draft_provider_id:
                prepared["canvas_draft_provider_task_id"] = draft_provider_id
            if tool_submission is not None:
                prepared["canvas_tool_submission_id"] = str(tool_submission.id)
                prepared["canvas_tool_run_id"] = str(tool_submission.run_id)
            if tool is not None:
                prepared["canvas_tool_canonical"] = tool.canonical.model_dump(
                    mode="json", by_alias=True, exclude_none=True
                )
            if adapter in RUNNINGHUB_ADAPTERS:
                from short_drama.service.canvas.generation.runninghub.runninghub_admission import (
                    freeze_runninghub_request,
                )

                freeze_runninghub_request(
                    self.generation, prepared, config, secret or {}, canvas.project_id
                )
                return prepared
            freeze_text_references(
                self.generation, prepared, canvas.project_id, adapter, config.capability_cache
            )
            if upscale_key:
                group = "referenceImages" if payload.input.mode == "image" else "referenceVideos"
                frozen_source = {group: [{"storageKey": upscale_key}]}
                freeze_video_references(
                    self.generation,
                    {"canvas_request": {"input": frozen_source}, "input": {}},
                    canvas.project_id,
                    adapter,
                )
                prepared["canvas_upscale"] = frozen_source
            if adapter in VIDEO_ADAPTERS:
                capability = config.capability_cache or {}
                freeze_video_references(
                    self.generation,
                    prepared,
                    canvas.project_id,
                    adapter,
                    channel_key=capability.get("canvas_channel_key", ""),
                    model=config.model_key,
                )
            parameters = None if upscale_key else frozen_canvas_parameters(payload, adapter)
            if parameters is not None:
                mask_id = parameters.get("mask_media_id")
                if mask_id:
                    mask = self.generation._validate_media(mask_id, "image")
                    if scope_of(self.session, mask) != (None, canvas.project_id):
                        raise NotFound("蒙版不存在或不属于当前项目")
                    if not mask.storage_locator.startswith("minio://"):
                        raise WorkflowError(
                            "canvas_reference_not_saved", "蒙版必须先保存为永久图片资源", 422
                        )
                prepared["canvas_parameters"] = parameters
            return prepared

        summary, fresh = self.generation.create_locked(
            payload.input.mode,
            request,
            key,
            request_hash=digest,
            prepare_transform=freeze,
            agent_managed=assistant_managed,
        )
        if secret is not None:
            record = self.generation.record_dao.for_task(int(summary["generation_id"]))[0]
            freeze_canvas_credentials(record, secret, catalog.configs._key_cipher())
        task = self.tasks.tasks.task(int(summary["generation_id"]))
        if old_task_id is not None:
            task.retry_of_id = old_task_id
        binding = self.tasks.register_locked(
            CanvasTaskRegistration(
                project_id=canvas.project_id,
                canvas_id=canvas.id,
                task_id=task.id,
                node_key=metadata.node_id,
                source_node_key=source_key,
                client_operation_id=metadata.client_operation_id,
            )
        )
        if tool is None:
            target["metadata"] = {
                **(target.get("metadata") or {}),
                "taskId": str(task.id),
                "taskClientOperationId": metadata.client_operation_id,
                "taskStatus": task.status,
                "taskStage": "queued",
                "taskProgress": 0,
                "status": "loading",
            }
            self.canvases._apply_document(
                canvas, CanvasDocument.model_validate(document), reason="generation_submit"
            )
        return self._project(canvas, task, binding), fresh

    def _draft_provider_id(self, canvas, payload, config, adapter, source) -> str:
        inputs = payload.input
        task_id = inputs.metadata.video_draft_source_task_id
        if (
            adapter != ARK_VIDEO
            or not is_seedance_25(config.model_key)
            or not task_id
            or inputs.reference_images
            or inputs.reference_videos
            or inputs.reference_audios
        ):
            raise GenerationRequestError("unsupported_video_operation")
        binding = self.runtime.binding(task_id, self.canvases.actor_id)
        if binding is None or binding.canvas_id != canvas.id:
            raise NotFound("本人画布样片任务不存在")
        _, task, _ = self._owned(task_id)
        records = self.runtime.records(task.id)
        record = records[-1] if records else None
        if (
            task.status != "succeeded"
            or not record
            or record.adapter != ARK_VIDEO
            or record.config_id != config.id
            or record.config_snapshot.get("model_key") != config.model_key
            or record.config_snapshot.get("base_url") != config.base_url
            or record.config_snapshot.get("credential_identity")
            != model_credential_identity(config)
            or not record.provider_task_id
            or record.request_data["canvas_request"]["input"]["config"].get("videoDraft")
            not in {True, "true"}
        ):
            raise WorkflowError("canvas_draft_unavailable", "样片未成功或原模型渠道已变更", 409)
        output = self.tasks.tasks.output(record.id, 0)
        if not output or source.get("metadata", {}).get("storageKey") != f"resource:{output[1].id}":
            raise WorkflowError("canvas_draft_unavailable", "样片已替换，请从原生成节点操作", 409)
        return record.provider_task_id

    def _validate_emotion_original(self, metadata: dict, canvas: ProjectCanvas) -> None:
        if metadata.get("edit") != "emotion":
            return
        emotion = metadata.get("emotion")
        key = emotion.get("sourceStorageKey") if isinstance(emotion, dict) else None
        if not isinstance(key, str) or not RESOURCE_KEY.fullmatch(key):
            raise WorkflowError(
                "canvas_reference_not_saved", "表情编辑原图必须先保存为永久图片", 422
            )
        media = self.generation._validate_media(resource_identifier(key), "image")
        if scope_of(self.session, media) != (None, canvas.project_id):
            raise NotFound("表情编辑原图不存在或不属于当前项目")
        if not media.storage_locator.startswith("minio://") or not media.format_code.startswith(
            "image/"
        ):
            raise WorkflowError(
                "canvas_reference_not_saved", "表情编辑原图必须先保存为永久图片", 422
            )

    def detail(self, identifier: int) -> dict:
        with self._transaction(lock_request_project=False):
            binding = self.runtime.binding(identifier, self.canvases.actor_id)
            if binding is None:
                return self.model_tests.runtime_locked(identifier)
            canvas = self.canvases.canvas_dao.canvas(binding.project_id, binding.canvas_id)
            if canvas is None:
                raise NotFound("活动画布不存在或无权访问")
            self.canvases.lock_existing_canvases([canvas])
            return self._project(*self._owned(identifier))

    def list(
        self,
        *,
        project_id: str | None = None,
        active_only=False,
        limit=30,
        client_operation_id: str | None = None,
        source_node_id: str | None = None,
    ) -> list[dict]:
        with self._transaction(lock_request_project=False):
            selected = self.runtime.canvas(project_id) if project_id is not None else None
            if project_id is not None and selected is None:
                raise NotFound("活动画布不存在或无权访问")
            canvas_id = selected.id if selected is not None else None
            identifiers = self.runtime.task_ids(
                self.canvases.actor_id,
                canvas_id,
                active_only,
                limit,
                client_operation_id,
                source_node_id,
            )
            originals = {selected.id: selected} if selected is not None else {}
            for identifier in identifiers:
                binding = self.runtime.binding(identifier, self.canvases.actor_id)
                if binding is None:
                    raise NotFound("本人画布任务不存在")
                canvas = self.canvases.canvas_dao.canvas(binding.project_id, binding.canvas_id)
                if canvas is None:
                    raise NotFound("活动画布不存在或无权访问")
                originals[canvas.id] = canvas
            self.canvases.lock_existing_canvases(list(originals.values()))
            # 空正文的当前读会锁住相邻任务的索引间隙。先按稳定顺序锁全部任务，
            # 避免列表持有前项的正文范围，再与后项 Worker 的任务锁形成循环。
            owned = [self._owned(identifier) for identifier in sorted(identifiers)]
            items = [self._project(*item) for item in owned]
            if canvas_id is None and source_node_id is None:
                items.extend(
                    self.model_tests.runtime_locked(identifier)
                    for identifier in CanvasModelTestDAO(self.session).task_ids(
                        self.canvases.actor_id,
                        active_only=active_only,
                        limit=limit,
                        client_operation_id=client_operation_id,
                    )
                )
            return sorted(
                items, key=lambda item: (item["updatedAt"], int(item["id"])), reverse=True
            )[:limit]

    def action(self, identifier: int, action: str) -> dict:
        with self._transaction(lock_request_project=False):
            if self.runtime.binding(identifier, self.canvases.actor_id) is None:
                self.model_tests.runtime_locked(identifier)
            else:
                self._owned(identifier)
        if action == "cancel":
            self.generation.cancel(identifier)
        elif action == "resume":
            self.generation.resume(identifier)
        else:
            raise Conflict("不支持的画布任务操作")
        return self.detail(identifier)

    def logs(self, identifier: int) -> list[dict]:
        with self._transaction(read_only=True):
            if self.runtime.binding(identifier, self.canvases.actor_id) is None:
                self.model_tests.runtime_locked(identifier)
                task = self._require(AsyncTask, identifier, for_update=False)
            else:
                _canvas, task, _binding = self._owned(identifier)
            records = self.runtime.records(task.id)
            return [
                {
                    "summary": f"第 {record.call_no} 次模型调用：{record.status}",
                    "level": "error" if record.status in {"failed", "unknown"} else "info",
                    "createdAt": iso(record.updated_at),
                }
                for record in records
            ]

    def text_replay(self, identifier: int, after: int = 0) -> dict:
        with self._transaction(lock_request_project=False):
            canvas, task, binding = self._owned(identifier)
            if task.service_type != "text":
                raise WorkflowError("canvas_text_task_required", "只有文本任务支持增量回放", 422)
            projected = self._project(canvas, task, binding)
            # 所有权读取可能已建立旧快照；与已锁定任务/记录使用相同的当前读。
            deltas = CanvasTextDAO(self.session).deltas(binding.id, after, lock=True)
            last = deltas[-1].sequence if deltas else after
            more = bool(CanvasTextDAO(self.session).deltas(binding.id, last, lock=True))
            return {
                "deltas": [
                    {
                        "id": str(delta.id),
                        "taskId": str(task.id),
                        "sequence": delta.sequence,
                        "content": delta.content,
                        "byteCount": delta.byte_count,
                        "createdAt": iso(delta.created_at),
                        "expiresAt": iso(delta.expires_at),
                    }
                    for delta in deltas
                ],
                "textDraft": projected.get("textDraft", ""),
                "finalText": projected.get("textDraft", "") if task.status == "succeeded" else "",
                "complete": task.status in {"succeeded", "failed", "cancelled"} and not more,
                "status": task.status,
                "stage": projected["stage"],
                "progress": projected["progress"],
                "error": projected["error"],
            }

    def _project(self, canvas: ProjectCanvas, task: AsyncTask, binding: CanvasTaskBinding) -> dict:
        records = self.runtime.records(task.id)
        if not records or "canvas_request" not in records[0].request_data:
            raise NotFound("画布任务缺少已冻结的准入请求")
        request = records[0].request_data["canvas_request"]
        tool = records[0].request_data.get("canvas_tool_canonical")
        latest = records[-1]
        metadata = request["input"]["metadata"]
        stage = canvas_task_stage(task, latest)
        error = safe_error(task.error)
        value = {
            "id": str(task.id),
            "projectId": canvas.source_key,
            "type": request["type"],
            "operation": request["operation"],
            "status": task.status,
            "progress": 100 if task.status == "succeeded" else 0,
            "stage": stage,
            "prompt": request["prompt"],
            "provider": records[0].config_snapshot.get("provider"),
            "model": records[0].config_snapshot.get("model_key"),
            "clientOperationId": binding.client_operation_id,
            "retryOf": str(task.retry_of_id) if task.retry_of_id else None,
            "attemptGroupId": metadata.get("attemptGroupId"),
            "clientContext": {
                "nodeId": binding.node_key,
                "sourceNodeId": binding.source_node_key,
                **({"source": metadata["source"]} if tool is not None else {}),
            },
            "inputJson": json.dumps(request["input"], ensure_ascii=False, separators=(",", ":")),
            "resultState": "NOT_AVAILABLE",
            "outputs": [],
            "delivery": [
                {
                    "outputIndex": item["output_index"] - 1,
                    "phase": transfer["phase"],
                    "downloadedBytes": transfer["downloaded_bytes"],
                    "uploadedBytes": transfer["uploaded_bytes"],
                    "totalBytes": transfer["total_bytes"],
                }
                for item in (latest.response_data or {}).get("media_manifest", [])
                if not item.get("ignored") and (transfer := item.get("transfer"))
            ],
            "error": error["message"] if error else None,
            "errorCode": error["code"] if error else None,
            "providerRequestId": latest.provider_task_id,
            "canRetry": not records[0].config_snapshot.get("agent_managed")
            and can_retry(task, latest),
            "canResume": bool(resume_action(task, latest)),
            "canCancel": task.status in {"queued", "running"} and not task.cancel_requested,
            "attempts": len(records),
            "createdAt": iso(task.created_at),
            "updatedAt": iso(task.updated_at),
            "startedAt": iso(task.started_at) if task.started_at else None,
            "completedAt": iso(task.finished_at) if task.finished_at else None,
        }
        if task.service_type == "text":
            value["textDraftSequence"] = CanvasTextDAO(self.session).task_usage(
                binding.id, lock=True
            )[0]
        results = None
        if task.status != "succeeded":
            if task.service_type == "text":
                value["textDraft"] = (latest.response_data or {}).get("canvas_text_draft", "")
                if latest.request_data.get("canvas_request", {}).get("operation") == "storyboard":
                    value["textDraft"] = latest.text_content or value["textDraft"]
            if latest.status == "succeeded":
                value["resultState"] = "PENDING_MATERIALIZATION"
                if task.service_type != "text" and tool is None:
                    results = self.tasks.materialize_locked(canvas, binding, task)
            if not results:
                return value
        if tool is not None:
            reply = validate_canvas_tool_reply(
                (latest.response_data or {}).get("canvas_tool_reply", {}), tool, submitted=True
            )
            body = {
                "mode": "text",
                "text": reply.content,
                "toolCalls": [
                    call.model_dump(by_alias=True, exclude_none=True) for call in reply.tool_calls
                ],
                **({"reasoning": reply.reasoning} if reply.reasoning else {}),
            }
            value["textDraft"] = reply.content
            value["resultState"] = "READY"
            value["resultJson"] = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
            return value
        if results is None:
            results = self.tasks.materialize_locked(canvas, binding, task)
        if not results:
            raise WorkflowError("output_not_ready", "成功任务尚无已归档的产物", 409)
        body = {"mode": task.service_type}
        if task.service_type == "text":
            body["text"] = results[0].content_json["content"]
            if "storyboard" in results[0].content_json:
                body["rows"] = results[0].content_json["storyboard"]["rows"]
                body["title"] = results[0].content_json["storyboardTitle"]
            reasoning = (latest.response_data or {}).get("canvas_reasoning")
            if isinstance(reasoning, str) and reasoning:
                body["reasoning"] = reasoning
            value["textDraft"] = body["text"]
        else:
            outputs = []
            grouped = {"image": [], "video": [], "audio": []}
            for result in results:
                content = result.content_json
                outputs.append(
                    {
                        "outputIndex": result.result_index,
                        "dataUrl": content["content"],
                        "url": content["content"],
                        "storageKey": content["storageKey"],
                        "bytes": content["bytes"],
                        "mimeType": content["mimeType"],
                        **{
                            key: content[source]
                            for key, source in (
                                ("width", "naturalWidth"),
                                ("height", "naturalHeight"),
                                ("durationMs", "durationMs"),
                            )
                            if source in content
                        },
                    }
                )
                value["outputs"].append(
                    {
                        "outputIndex": result.result_index,
                        "mediaType": result.kind,
                        "materializedAssetId": content["assetId"],
                    }
                )
                grouped[result.kind].append(outputs[-1])
            if not outputs:
                raise WorkflowError("output_not_ready", "成功任务尚无已归档的产物", 409)
            if latest.adapter in RUNNINGHUB_ADAPTERS:
                for kind, items in grouped.items():
                    if items:
                        if kind == "image":
                            body["images"] = items
                        elif kind == "video":
                            body["videos"] = items[-1:]
                        else:
                            body[kind] = items[-1]
                body["mode"] = (
                    "audio" if grouped["audio"] else "video" if grouped["video"] else "image"
                )
            else:
                kind = task.service_type
                body[f"{kind}s" if kind in {"image", "video"} else kind] = (
                    grouped[kind] if kind in {"image", "video"} else outputs[0]
                )
                if latest.adapter == ARK_VIDEO and grouped["image"]:
                    body["images"] = grouped["image"]
                    body["nativeLastFrameOutputIndex"] = grouped["image"][0]["outputIndex"]
                if latest.adapter == ARK_VIDEO and request["input"]["config"].get("videoDraft") in {
                    True,
                    "true",
                }:
                    body["videoDraft"] = {
                        "modelId": str(latest.config_id),
                        "resolutions": ark_draft_final_resolutions(
                            latest.config_snapshot["model_key"]
                        ),
                    }
            if body["mode"] in {"image", "video"} and grouped[body["mode"]]:
                preview = grouped[body["mode"]][0]
                value.update(previewUrl=preview["url"], previewKind=body["mode"])
        value["resultState"] = "READY"
        value["resultJson"] = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        return value
