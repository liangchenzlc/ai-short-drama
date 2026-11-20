"""以执行记录及已归档媒体构建原版产物，不读取客户端结果 URL。"""

from copy import deepcopy
from hashlib import sha256

from pydantic import ValidationError

from short_drama.ai.adapters.runninghub.adapters import RUNNINGHUB_ADAPTERS
from short_drama.ai.adapters.runninghub.workflow import RUNNINGHUB_WORKFLOW
from short_drama.ai.adapters.video.ark_video import ark_draft_final_resolutions
from short_drama.ai.adapters.video.config import ARK_VIDEO
from short_drama.core.exceptions import WorkflowError
from short_drama.dao.canvas.library.library import CanvasLibraryDAO
from short_drama.domain import CanvasLibraryAsset, CanvasLibraryAssetReference, CanvasResult
from short_drama.schemas.canvas.library.library import CanvasLibraryDocument
from short_drama.service.canvas.document.audit import iso
from short_drama.utils.snowflake import next_id


def materialize_effect_key(task_id: str | int, index: int) -> str:
    return f"materialize:{task_id}:{index}"


def generated_asset_id(task_id: str | int, index: int) -> str:
    return "generation_" + sha256(materialize_effect_key(task_id, index).encode()).hexdigest()


def delivery_indices(service, task, record) -> list[int]:
    if task.service_type == "text":
        return [0] if (record.text_content or "").strip() else []
    rows = service.tasks.outputs(record.id)
    manifest = (record.response_data or {}).get("media_manifest")
    if manifest is None:
        if task.status != "succeeded":
            return []
    else:
        saved = {
            item["output_index"]: item["asset_id"]
            for item in manifest
            if item.get("saved") and not item.get("ignored")
        }
        rows = [
            (asset, media)
            for asset, media in rows
            if saved.get(asset.output_index) == str(asset.id)
        ]
    if record.adapter == RUNNINGHUB_WORKFLOW:
        first = min((item["output_index"] for item in manifest), default=None) if manifest else None
        return [
            asset.output_index - 1
            for asset, _media in rows
            if asset.output_index == (first if manifest is not None else rows[0][0].output_index)
        ]
    if record.adapter not in RUNNINGHUB_ADAPTERS:
        return [asset.output_index - 1 for asset, _media in rows]
    confirmed = {asset.output_index for asset, _media in rows}
    unresolved = {
        item["output_index"]
        for item in manifest or []
        if not item.get("ignored") and item["output_index"] not in confirmed
    }
    last = {
        kind: max(
            (asset.output_index for asset, _media in rows if asset.media_type == kind),
            default=None,
        )
        for kind in ("video", "audio")
    }
    return [
        asset.output_index - 1
        for asset, _media in rows
        if asset.media_type == "image"
        or asset.output_index == last.get(asset.media_type)
        and not any(index > asset.output_index for index in unresolved)
    ]


def durable_output(
    service, canvas, task, record, index: int, *, binding=None
) -> tuple[str, dict, int | None]:
    if task.service_type == "text":
        if index != 0:
            raise WorkflowError("invalid_params", "文本任务只能绑定 outputIndex 0", 422)
        content = (record.text_content or "").strip()
        if not content:
            raise WorkflowError("output_not_ready", "文本任务还没有可绑定的结果", 409)
        request = getattr(record, "request_data", {}).get("canvas_request", {})
        if request.get("operation") == "storyboard":
            from short_drama.service.canvas.document.storyboard.storyboard import (
                canvas_storyboard_result,
            )

            structured = canvas_storyboard_result(content, request, str(task.id))
            return (
                "text",
                {
                    "content": content,
                    "storyboard": {"rows": structured["rows"]},
                    "storyboardTitle": structured["title"],
                },
                None,
            )
        return "text", {"content": content}, None
    output = service.tasks.output(record.id, index)
    if output is None:
        raise WorkflowError("output_not_ready", "任务产物尚未归档，不能绑定到画布", 409)
    if index not in delivery_indices(service, task, record):
        if record.adapter in {*RUNNINGHUB_ADAPTERS, RUNNINGHUB_WORKFLOW}:
            raise WorkflowError("output_not_available", "此产物不在 RunningHub 最终交付结果中", 422)
        raise WorkflowError("output_not_ready", "任务产物尚未归档，不能绑定到画布", 409)
    asset, media = output
    ark_last_frame = record.adapter == ARK_VIDEO and index == 1 and asset.media_type == "image"
    kind = (
        asset.media_type
        if record.adapter in RUNNINGHUB_ADAPTERS or ark_last_frame
        else task.service_type
    )
    if (
        asset.media_type != kind
        or media.project_id != canvas.project_id
        or media.created_by != service.canvases.actor_id
        or not media.storage_locator.startswith("minio://")
        or not media.format_code.startswith(kind + "/")
    ):
        raise WorkflowError("resource_mismatch", "任务媒体的作者、项目或类型不匹配", 409)
    url = f"/api/v1/canvas-runtime/resources/{media.id}/file"
    storage_key = f"resource:{media.id}"
    data = {"storageKey": storage_key, "bytes": media.byte_size, "mimeType": media.format_code}
    data["dataUrl" if kind == "image" else "url"] = url
    if kind in {"image", "video"}:
        data.update(width=media.width, height=media.height)
    if media.duration_ms is not None:
        data["durationMs"] = media.duration_ms
    library = CanvasLibraryDAO(service.session)
    key = generated_asset_id(task.id, index)
    existing = library.asset(key, lock=True)
    if existing is None:
        # 已附着的旧版身份仍有效，不为切换交付入口重建同一份产物。
        existing = library.asset(f"generated:{task.id}:{index}", lock=True)
    if existing is not None:
        references = library.references(existing.id)
        if (
            existing.user_id != service.canvases.actor_id
            or existing.project_id != canvas.project_id
            or existing.kind != kind
            or (existing.payload_json.get("data") or {}).get("storageKey") != storage_key
            or not any(reference.media_id == media.id for reference in references)
        ):
            raise WorkflowError("resource_mismatch", "已交付素材与本次任务产物不一致", 409)
        key = existing.source_key
    values = service.canvases.audit() if existing is None else None
    title = {"image": "生成图片", "video": "生成视频", "audio": "生成音频"}[kind]
    version_key = f"version:{task.id}" + (f":{index}" if index else "")
    metadata = {
        "source": "generation-task",
        "generationEffectKey": materialize_effect_key(task.id, index),
        "canvasId": canvas.source_key,
        "taskId": str(task.id),
        "outputIndex": index,
    }
    if binding is not None:
        metadata["nodeId"] = binding.node_key
    try:
        document = CanvasLibraryDocument.model_validate(
            {
                "id": key,
                "kind": kind,
                "title": title,
                "category": "material",
                "status": "confirmed",
                "primaryVersionId": sha256(version_key.encode()).hexdigest()[:32],
                "coverUrl": url,
                "tags": ["生成"],
                "source": "生成任务",
                "data": data,
                "metadata": metadata,
                **(
                    {
                        "createdAt": iso(values["created_at"]),
                        "updatedAt": iso(values["updated_at"]),
                    }
                    if values is not None
                    else {}
                ),
            }
        )
    except ValidationError:
        raise WorkflowError(
            "resource_metadata_incomplete", "任务媒体缺少有效的实际元数据，不能绑定到画布", 409
        ) from None
    if values is not None:
        service.session.add(
            CanvasLibraryAsset(
                **values,
                user_id=service.canvases.actor_id,
                project_id=canvas.project_id,
                source_key=key,
                kind=kind,
                title=document.title,
                category=document.category,
                status=document.status,
                payload_json=document.model_dump(mode="json", by_alias=True, exclude_none=True),
            )
        )
        service.session.flush()
        service.session.add(
            CanvasLibraryAssetReference(
                id=next_id(),
                library_asset_id=values["id"],
                media_id=media.id,
                binary_id=None,
            )
        )
    content = {
        "content": url,
        "storageKey": storage_key,
        "resourceId": str(media.id),
        "assetId": key,
        "mimeType": media.format_code,
        **{
            key: value
            for key, value in {
                "bytes": media.byte_size,
                "naturalWidth": media.width,
                "naturalHeight": media.height,
                "durationMs": media.duration_ms,
            }.items()
            if value is not None
        },
    }
    if kind == "video" and record.adapter == ARK_VIDEO:
        config = record.request_data["canvas_request"]["input"]["config"]
        if config.get("videoDraft") in {True, "true"}:
            content["videoDraftInfo"] = {
                "modelId": str(record.config_id),
                "resolutions": ark_draft_final_resolutions(record.config_snapshot["model_key"]),
            }
    return kind, content, media.id


def generation_metadata(
    metadata: dict,
    result: CanvasResult,
    task_id: str,
    effect_key: str,
    *,
    task_status: str = "succeeded",
    task_stage: str | None = None,
) -> dict:
    value = deepcopy(metadata)
    if "videoDraftInfo" in result.content_json:
        value["videoDraftInfo"] = result.content_json["videoDraftInfo"]
    elif result.kind == "video":
        value.pop("videoDraftInfo", None)
    if "storyboard" in result.content_json:
        from short_drama.service.canvas.document.storyboard.storyboard import CINEMATIC_COLUMNS

        original = value.get("storyboard") or {}
        value["storyboard"] = {
            "rows": deepcopy(result.content_json["storyboard"]["rows"]),
            "visibleColumns": list(
                dict.fromkeys(CINEMATIC_COLUMNS + (original.get("visibleColumns") or []))
            ),
            "referenceNodeIds": deepcopy(original.get("referenceNodeIds") or []),
        }
    for key, item in result.content_json.items():
        if key == "resourceId":
            continue
        if isinstance(item, str) and item or type(item) in {float, int} and item > 0:
            value[key] = item
    if result.kind != "text":
        value.update(nodeRole="result", resultOrigin="generated")
    value.update(
        status="success",
        taskId=task_id,
        taskStatus=task_status,
        taskProgress=100 if task_status == "succeeded" else value.get("taskProgress", 0),
    )
    if task_status == "succeeded":
        for key in (
            "errorDetails",
            "generationErrorCode",
            "resourceReloadAvailable",
            "failedPromptFingerprint",
            "failedInputFingerprint",
        ):
            value[key] = None
    else:
        value["taskStage"] = task_stage
    keys = value.get("generationEffectKeys")
    keys = (
        [key for key in keys if isinstance(key, str) and key.strip()]
        if isinstance(keys, list)
        else []
    )
    if effect_key not in keys:
        keys.append(effect_key)
    value["generationEffectKeys"] = keys
    return value
