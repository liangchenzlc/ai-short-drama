"""Extract durable project frames from authorized shot or canvas videos outside DB locks."""

import hashlib
import io
import re
import subprocess
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.core.config import Settings
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.domain import (
    AIGenerationRecord,
    CanvasTaskBinding,
    MediaAsset,
    MediaFile,
    Project,
    ProjectCanvas,
    ShotScript,
    ShotVideo,
)
from short_drama.schemas.assistant.operations.video_frame import ExtractVideoFrame
from short_drama.schemas.base import UINT64_MAX
from short_drama.schemas.canvas.document.canvas import CanvasDocument
from short_drama.service.assistant.operations.canvas import AssistantCanvasService
from short_drama.service.assistant.operations.canvas_media import canvas_media_actor
from short_drama.service.assistant.operations.invocation import (
    BusinessInvocationService,
    require_invocation_subject,
)
from short_drama.service.canvas.document.canvas import CanvasService
from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer
from short_drama.service.media.files.files import MediaFileService
from short_drama.service.media.files.image_upload import inspect_image_upload
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.files.upload_cleanup import cleanup_unreferenced_uploads
from short_drama.service.media.processing.render_tools import executable
from short_drama.storage.minio import MinioStorage

MAX_VIDEO_BYTES = 200 * 1024**2
MAX_EXTRACTED_FRAME_BYTES = 20 * 1024**2
_RESOURCE_KEY = re.compile(r"^resource:([1-9][0-9]*)$")
_RESOURCE_URL = re.compile(r"^/api/(?:v1/canvas-runtime/)?resources/([1-9][0-9]*)(?:/.*)?$")
_POSITION_LABELS = {"last": "尾帧", "first": "首帧", "timestamp": "抽帧"}


def resolve_target_timestamp_ms(
    duration_ms: int,
    frame_position: str,
    offset_ms: int,
    timestamp_ms: int | None,
) -> int:
    if duration_ms <= 0:
        raise WorkflowError("video_frame_invalid_duration", "源视频时长无效，无法抽帧", 422)
    if frame_position == "first":
        return 0
    if frame_position == "last":
        back = offset_ms if offset_ms > 0 else 40
        return max(0, duration_ms - back)
    if timestamp_ms is None or timestamp_ms > duration_ms:
        raise WorkflowError(
            "video_frame_out_of_range",
            f"指定时间点 {timestamp_ms}ms 超过视频时长 {duration_ms}ms",
            422,
        )
    return timestamp_ms


def _run_ffmpeg_frame(settings: Settings, path: Path, args: list[str]) -> bytes:
    command = [
        executable(settings.render_ffmpeg_path),
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        *args,
        "-frames:v",
        "1",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "pipe:1",
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        timeout=45,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode == 0 and 0 < len(result.stdout) <= MAX_EXTRACTED_FRAME_BYTES:
        return result.stdout
    return b""


def extract_png_frame(
    settings: Settings, video_path: Path, frame_position: str, target_ms: int
) -> bytes:
    attempts: list[list[str]] = [["-ss", f"{target_ms / 1000:.3f}", "-i", str(video_path)]]
    if frame_position == "last":
        attempts.append(["-sseof", "-0.15", "-i", str(video_path)])
    attempts.append(["-i", str(video_path)])
    for args in attempts:
        data = _run_ffmpeg_frame(settings, video_path, args)
        if data:
            return data
    raise WorkflowError("video_frame_extract_failed", "无法从源视频解码指定帧", 422)


def _node_video_media_id(
    session: Session, owner: int, canvas_id: int, node: dict[str, Any]
) -> int | None:
    metadata = node.get("metadata") or {}
    for field in ("storageKey", "content", "url", "previewContent"):
        value = metadata.get(field)
        if not isinstance(value, str):
            continue
        match = _RESOURCE_KEY.fullmatch(value) or _RESOURCE_URL.fullmatch(value)
        if match:
            return int(match.group(1))
    return session.scalar(
        select(MediaAsset.media_id)
        .join(AIGenerationRecord, AIGenerationRecord.id == MediaAsset.record_id)
        .join(CanvasTaskBinding, CanvasTaskBinding.async_task_id == AIGenerationRecord.task_id)
        .where(
            CanvasTaskBinding.canvas_id == canvas_id,
            CanvasTaskBinding.initiated_by == owner,
            (CanvasTaskBinding.node_key == node["id"])
            | (CanvasTaskBinding.source_node_key == node["id"]),
            MediaAsset.media_type == "video",
        )
        .order_by(MediaAsset.id.desc())
        .limit(1)
    )


def _resolve_shot_video_locked(
    session: Session, identity: Any, values: ExtractVideoFrame
) -> tuple[MediaFile, dict[str, Any]]:
    execution = identity.scope.execution_target or {}
    if execution and execution.get("mode") != "standard":
        raise WorkflowError("business_workspace_scope", "分镜视频抽帧仅支持标准短剧工作台", 403)
    if not identity.scope.standard_workspace_scope:
        require_invocation_subject(identity, "shot", values.shot_id)
    shot = session.scalar(
        select(ShotScript).where(
            ShotScript.id == values.shot_id,
            ShotScript.project_id == values.project_id,
            ShotScript.deleted_at.is_(None),
        )
    )
    if shot is None:
        raise NotFound("目标分镜不存在或已删除")
    if execution and (
        str(shot.workspace_id) != execution.get("workspace_id")
        or (execution.get("episode_id") and str(shot.episode_id) != execution["episode_id"])
    ):
        raise WorkflowError("business_subject_scope", "分镜超出本次工作台或分集范围", 403)
    video = session.scalar(
        select(ShotVideo).where(ShotVideo.shot_id == shot.id, ShotVideo.active_slot == 1)
    )
    media = session.get(MediaFile, video.media_id) if video and video.media_id else None
    if (
        media is None
        or media.project_id != values.project_id
        or not media.storage_locator.startswith("minio://")
        or not media.format_code.startswith("video/")
    ):
        raise NotFound("目标分镜暂无可抽帧的已保存视频")
    return media, {
        "source_title": shot.title or f"分镜 {shot.position}",
        "workspace_id": str(shot.workspace_id),
        "episode_id": str(shot.episode_id),
    }


def _resolve_canvas_video_locked(
    session: Session, identity: Any, values: ExtractVideoFrame
) -> tuple[MediaFile, dict[str, Any]]:
    execution = identity.scope.execution_target or {}
    if execution and execution.get("mode") != "infinite_canvas":
        raise WorkflowError("business_workspace_scope", "画布视频抽帧仅支持无限画布模式", 403)
    require_invocation_subject(identity, "canvas_node", values.node_id)
    owner = identity.actor.user_id
    with canvas_media_actor(session, owner):
        project = session.scalar(
            select(Project).where(
                Project.id == values.project_id,
                Project.owner_user_id == owner,
                Project.workspace_mode == "infinite_canvas",
                Project.archived_at.is_(None),
            )
        )
        canvas = (
            session.scalar(
                select(ProjectCanvas).where(
                    ProjectCanvas.project_id == project.id,
                    ProjectCanvas.source_key == values.canvas_id,
                    ProjectCanvas.archived_at.is_(None),
                )
            )
            if project is not None
            else None
        )
        if canvas is None:
            raise NotFound("目标画布不存在或无权访问")
        document = CanvasService(session)._document(canvas, private=True, lock=False)
    node = next((item for item in document["nodes"] if item["id"] == values.node_id), None)
    if node is None or node.get("type") != "video":
        raise NotFound("目标视频节点不存在或不是视频节点")
    media_id = _node_video_media_id(session, owner, canvas.id, node)
    media = session.get(MediaFile, media_id) if media_id else None
    if (
        media is None
        or media.project_id != values.project_id
        or not media.storage_locator.startswith("minio://")
        or not media.format_code.startswith("video/")
    ):
        raise NotFound("目标画布视频节点暂无可抽帧的已保存视频")
    return media, {"source_title": node.get("title") or "视频", "canvas_id": canvas.source_key}


def _resolve_source_video_locked(
    session: Session, identity: Any, values: ExtractVideoFrame
) -> tuple[MediaFile, dict[str, Any]]:
    if values.source_kind == "shot_video":
        return _resolve_shot_video_locked(session, identity, values)
    return _resolve_canvas_video_locked(session, identity, values)


def _download_extract_and_upload(
    settings: Settings,
    storage: MinioStorage,
    descriptor: dict[str, Any],
    values: ExtractVideoFrame,
) -> dict[str, Any]:
    files = StorageService(storage, settings)
    with files.open(descriptor["storage_locator"]) as stream:
        data = stream.read(MAX_VIDEO_BYTES + 1)
    if not data or len(data) > MAX_VIDEO_BYTES:
        raise WorkflowError(
            "video_frame_source_too_large", "源视频文件为空或超过 200 MiB 上限", 422
        )
    expected = descriptor.get("checksum_sha256")
    if expected and hashlib.sha256(data).hexdigest() != expected:
        raise Conflict("源视频文件内容校验不一致")
    with TemporaryDirectory(prefix="video-frame-") as directory:
        video_path = Path(directory) / "source.mp4"
        video_path.write_bytes(data)
        probed = VideoRenderer(settings).probe(video_path)
        duration_ms = probed["duration_ms"]
        target_ms = resolve_target_timestamp_ms(
            duration_ms, values.frame_position, values.offset_ms, values.timestamp_ms
        )
        png_bytes = extract_png_frame(settings, video_path, values.frame_position, target_ms)
    inspected = inspect_image_upload(io.BytesIO(png_bytes))
    try:
        stored = files.upload(
            inspected.stream, length=inspected.byte_size, content_type=inspected.content_type
        )
    finally:
        inspected.stream.close()
    return {
        "stored": stored,
        "checksum": inspected.checksum_sha256,
        "width": inspected.width,
        "height": inspected.height,
        "content_type": inspected.content_type,
        "byte_size": inspected.byte_size,
        "extracted_at_ms": target_ms,
        "source_duration_ms": duration_ms,
        "source_media_id": descriptor["source_media_id"],
        "source_meta": descriptor["source_meta"],
    }


def _cleanup_prepared(factory: Any, settings: Settings, stored: Any) -> None:
    client = MinioStorage(settings)
    try:
        with factory() as session:
            cleanup_unreferenced_uploads(session, StorageService(client, settings), [stored])
    finally:
        client.close()


def prepare_extract_video_frame(
    values: ExtractVideoFrame, context: Any, tool_call_id: str
) -> dict[str, Any]:
    from short_drama.agent.context.business_scope import assistant_invocation_locked
    from short_drama.agent.tools.runtime import execution_locked

    with context.factory() as session:
        with session.begin():
            conversation, task, run, operation = execution_locked(session, context, tool_call_id)
            identity = assistant_invocation_locked(session, conversation, task, run, operation)
            BusinessInvocationService(session, context.settings)._authorize(
                identity, "workbench__extract_video_frame", values, mutating=True
            )
            media, source_meta = _resolve_source_video_locked(session, identity, values)
            descriptor = {
                "source_media_id": str(media.id),
                "storage_locator": media.storage_locator,
                "checksum_sha256": media.checksum_sha256,
                "source_meta": source_meta,
            }
    client = MinioStorage(context.settings)
    try:
        prepared = _download_extract_and_upload(context.settings, client, descriptor, values)
    finally:
        client.close()
    stored = prepared["stored"]
    prepared["cleanup"] = lambda: _cleanup_prepared(context.factory, context.settings, stored)
    return prepared


def _frame_node_size(width: int, height: int) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        return 720, 405
    if width >= height:
        return 720, max(240, round(720 * height / width))
    return max(240, round(405 * width / height)), 405


def _build_frame_node(
    source_node: dict[str, Any],
    node_key: str,
    values: ExtractVideoFrame,
    media: MediaFile,
    prepared: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    width, height = _frame_node_size(prepared["width"], prepared["height"])
    label = _POSITION_LABELS[values.frame_position]
    title = values.node_title or f"{source_node.get('title') or '视频'} · {label}"
    resource_url = f"/api/v1/canvas-runtime/resources/{media.id}/file"
    return title, {
        "id": node_key,
        "type": "image",
        "title": title,
        "position": {
            "x": source_node["position"]["x"] + source_node["width"] + 120,
            "y": source_node["position"]["y"],
        },
        "width": width,
        "height": height,
        "metadata": {
            "nodeRole": "result",
            "resultOrigin": "video_frame_extract",
            "generatedFromNodeId": values.node_id,
            "videoFrameSourceNodeId": values.node_id,
            "videoFrameTimeMs": prepared["extracted_at_ms"],
            "storageKey": f"resource:{media.id}",
            "content": resource_url,
            "previewContent": resource_url,
            "mimeType": prepared["content_type"],
            "bytes": prepared["byte_size"],
            "naturalWidth": prepared["width"],
            "naturalHeight": prepared["height"],
            "status": "idle",
        },
    }


def _attach_canvas_frame_node_locked(
    session: Session,
    owner: int,
    values: ExtractVideoFrame,
    receipt_id: int,
    media: MediaFile,
    prepared: dict[str, Any],
) -> dict[str, Any]:
    with canvas_media_actor(session, owner):
        canvas = session.scalar(
            select(ProjectCanvas)
            .where(
                ProjectCanvas.project_id == values.project_id,
                ProjectCanvas.source_key == values.canvas_id,
                ProjectCanvas.archived_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if canvas is None:
            raise NotFound("目标画布已删除或无权访问")
        if canvas.row_version == UINT64_MAX:
            raise Conflict("画布版本已达到上限，无法追加抽帧节点")
        native = CanvasService(session)
        document = native._document(canvas, private=True, lock=True, refresh=True)
        source_node = next(
            (item for item in document["nodes"] if item["id"] == values.node_id), None
        )
        if source_node is None or source_node.get("type") != "video":
            raise NotFound("目标视频节点已删除或类型变化")
        node_key = f"assistant-{receipt_id}-frame"
        edge_key = f"assistant-{receipt_id}-edge-frame"
        title, new_node = _build_frame_node(source_node, node_key, values, media, prepared)
        new_edge = {"id": edge_key, "fromNodeId": values.node_id, "toNodeId": node_key}
        document["nodes"].append(new_node)
        document["connections"].append(new_edge)
        native._apply_document(canvas, CanvasDocument.model_validate(document))
        versions = AssistantCanvasService(session)._versions(native, canvas)[node_key]
        z_index = len(document["nodes"]) - 1
        edge_pos = len(document["connections"]) - 1
    return {
        "canvas_id": values.canvas_id,
        "canvas_revision": str(canvas.row_version),
        "node_id": node_key,
        "row_version": versions["row_version"],
        "private_revision": versions["private_revision"],
        "changes": [
            {
                "kind": "canvas_node",
                "id": node_key,
                "before": None,
                "after": {
                    "document": deepcopy(new_node),
                    **versions,
                    "deleted": False,
                    "z_index": z_index,
                },
            },
            {
                "kind": "canvas_edge",
                "id": edge_key,
                "before": None,
                "after": deepcopy(new_edge),
                "before_position": None,
                "after_position": edge_pos,
            },
        ],
        "result_ref": {
            "kind": "canvas_node",
            "id": node_key,
            "name": title,
            "project_id": str(values.project_id),
            "canvas_id": values.canvas_id,
            "row_version": versions["row_version"],
            "private_revision": versions["private_revision"],
            "status": "created",
        },
    }


def extract_video_frame_locked(
    session: Session,
    identity: Any,
    values: ExtractVideoFrame,
    receipt_id: int,
    settings: Settings | None,
) -> dict[str, Any]:
    prepared = session.info.get("tool_prepared")
    if prepared is None:
        raise WorkflowError("video_frame_prepare_required", "视频抽帧缺少预提取上下文", 500)
    media_source, source_meta = _resolve_source_video_locked(session, identity, values)
    if str(media_source.id) != prepared["source_media_id"]:
        raise Conflict("源视频已更新，请重新提取视频帧")
    label = _POSITION_LABELS[values.frame_position]
    filename = f"{source_meta['source_title']}_{label}.png"
    media = MediaFileService(session).record_upload_locked(
        prepared["stored"],
        name=filename,
        checksum=prepared["checksum"],
        metadata={"width": prepared["width"], "height": prepared["height"]},
        scope=(None, int(values.project_id)),
    )
    prepared["consumed"] = True
    result: dict[str, Any] = {
        "project_id": str(values.project_id),
        "source_kind": values.source_kind,
        "source_media_id": str(media_source.id),
        "media_id": str(media.id),
        "storage_key": f"resource:{media.id}",
        "mime_type": media.format_code,
        "width": prepared["width"],
        "height": prepared["height"],
        "frame_position": values.frame_position,
        "extracted_at_ms": prepared["extracted_at_ms"],
        "source_duration_ms": prepared["source_duration_ms"],
        "changes": [],
        "result_refs": [
            {
                "kind": "media",
                "id": str(media.id),
                "project_id": str(values.project_id),
                **({"source_shot_id": str(values.shot_id)} if values.shot_id else {}),
            }
        ],
    }
    if values.source_kind == "shot_video":
        result["shot_id"] = str(values.shot_id)
        result["workspace_id"] = source_meta["workspace_id"]
        result["episode_id"] = source_meta["episode_id"]
    elif values.create_canvas_node:
        attached = _attach_canvas_frame_node_locked(
            session, identity.actor.user_id, values, receipt_id, media, prepared
        )
        result.update(
            canvas_id=attached["canvas_id"],
            canvas_revision=attached["canvas_revision"],
            node_id=attached["node_id"],
            row_version=attached["row_version"],
            private_revision=attached["private_revision"],
            changes=attached["changes"],
        )
        result["result_refs"].append(attached["result_ref"])
    else:
        result["canvas_id"] = values.canvas_id
    return result
