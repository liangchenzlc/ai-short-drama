"""Integration test for Phase 1.5 video frame extraction and dual-channel admission."""

import hashlib
import io
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from short_drama.agent.runtime.executor import AgentRuntime
from short_drama.core.config import Settings
from short_drama.dao.assistant.context.context import AssistantContextDAO
from short_drama.domain import (
    AgentRun,
    AgentTask,
    MediaFile,
    ProjectCanvas,
    ShotVideo,
)
from short_drama.schemas.assistant.operations.image import ReadImageContent
from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
from short_drama.schemas.canvas.document.canvas import CanvasDocument
from short_drama.service.assistant.context.subject import freeze_subject
from short_drama.service.assistant.operations.image import read_business_image_bytes
from short_drama.service.assistant.operations.invocation import (
    BusinessInvocation,
    InvocationScope,
)
from short_drama.service.canvas.document.canvas import CanvasService
from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.media.files.files import MediaFileService
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.processing.render_tools import executable
from short_drama.service.projects.management.project import ProjectService
from short_drama.storage.minio import MinioStorage
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace as harness_workspace,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_actor,
    task_service,
)
from tests.support.assistant_runtime import RuntimeTransport, calls
from tests.support.model_config import ModelConfigFixture

pytestmark = pytest.mark.integration


def _make_sample_mp4(settings: Settings) -> bytes:
    with TemporaryDirectory(prefix="sample-mp4-") as directory:
        target = Path(directory) / "clip.mp4"
        result = subprocess.run(
            [
                executable(settings.render_ffmpeg_path),
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=10:duration=1.2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(target),
            ],
            capture_output=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
        return target.read_bytes()


def _make_png_bytes(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), color).save(buf, format="PNG")
    return buf.getvalue()


def _upload_media_locked(session, storage, project_id, data, mime, name, metadata):
    stored = storage.upload(io.BytesIO(data), length=len(data), content_type=mime)
    media = MediaFileService(session).record_upload_locked(
        stored,
        name=name,
        checksum=hashlib.sha256(data).hexdigest(),
        metadata=metadata,
        scope=(None, project_id),
    )
    return stored, media


def _new_task(workspace):
    factory, settings, model = workspace
    with factory() as session:
        service = task_service(session, settings)
        conversation = service.create_global_conversation({}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id,
            {"content": "讨论镜头节奏", "model_config_id": model},
            uuid4().hex,
        )
        return conversation, accepted


def _tool_result(body: dict, call_id: str) -> dict:
    return json.loads(
        next(item["content"] for item in body["messages"] if item.get("tool_call_id") == call_id)
    )


def _seed_standard_project(factory, files, mp4_bytes, mp4_meta, uploaded_locators):
    with factory() as session:
        session.info["actor"] = task_actor()
        video_model = ModelConfigFixture(session).create(
            {
                "service_type": "video",
                "name": "Seedance 2.5 Test",
                "model_key": "doubao-seedance-2-5-260128",
                "provider": "volcengine-ark-video",
                "base_url": "https://ark.cn-beijing.volces.com/api/v3",
            }
        )
        project = ProjectService(session).create_project({"name": "尾帧接力标准测试"})
        workspace_id = int(project.active_workspace_id)
        ep_mut, _ = EpisodeService(session).create(
            int(project.id),
            workspace_id,
            {"title": "第 1 集", "episodes_version": 1},
            idempotency_key=uuid4().hex,
        )
        episode = ep_mut.episode
        sb = ProjectStoryboardService(session)
        s1_mut, _ = sb.create(
            int(project.id),
            workspace_id,
            int(episode.id),
            {"title": "镜01", "script": "角色推门进入", "duration_ms": 5000, "shots_version": 1},
            idempotency_key=uuid4().hex,
        )
        s2_mut, _ = sb.create(
            int(project.id),
            workspace_id,
            int(episode.id),
            {
                "title": "镜02",
                "script": "承接推门动作转身看桌",
                "duration_ms": 5000,
                "shots_version": s1_mut.shots_version,
            },
            idempotency_key=uuid4().hex,
        )
        shot1, shot2 = s1_mut.shot, s2_mut.shot
    with factory.begin() as session:
        session.info["actor"] = task_actor()
        stored_vid, media_vid = _upload_media_locked(
            session, files, int(project.id), mp4_bytes, "video/mp4", "shot1.mp4", mp4_meta
        )
        uploaded_locators.append(stored_vid.storage_locator)
        session.add(
            ShotVideo(
                id=next_id(),
                project_id=int(project.id),
                shot_id=int(shot1.id),
                media_id=media_vid.id,
                active_slot=1,
            )
        )
    return {
        "project_id": str(project.id),
        "workspace_id": str(workspace_id),
        "episode_id": str(episode.id),
        "shot1_id": str(shot1.id),
        "shot2_id": str(shot2.id),
        "shot2_version": str(shot2.row_version),
        "video_model_id": str(video_model.id),
        "video_model_version": str(video_model.row_version),
    }


def _seed_canvas_project(factory, files, mp4_bytes, mp4_meta, video_model_id, uploaded_locators):
    with factory() as session:
        session.info["actor"] = task_actor()
        project = ProjectService(session).create_project(
            {"name": "画布尾帧与双通道测试", "workspace_mode": "infinite_canvas"},
            idempotency_key=uuid4().hex,
        )
        canvas = session.get(ProjectCanvas, int(project.primary_canvas_id))
        canvas_key = canvas.source_key
    with factory.begin() as session:
        session.info["actor"] = task_actor()
        stored_cv, media_cv = _upload_media_locked(
            session, files, int(project.id), mp4_bytes, "video/mp4", "node1.mp4", mp4_meta
        )
        uploaded_locators.append(stored_cv.storage_locator)
        extra_ids = []
        for idx, color in enumerate(((180, 40, 40), (40, 180, 40)), 1):
            st, md = _upload_media_locked(
                session,
                files,
                int(project.id),
                _make_png_bytes(color),
                "image/png",
                f"ref{idx}.png",
                {"width": 320, "height": 180},
            )
            uploaded_locators.append(st.storage_locator)
            extra_ids.append(str(md.id))
        canvas = session.scalar(
            select(ProjectCanvas).where(
                ProjectCanvas.project_id == int(project.id),
                ProjectCanvas.source_key == canvas_key,
            )
        )
        doc = {
            "id": canvas_key,
            "title": "泳道测试画布",
            "nodes": [
                {
                    "id": "vid-1",
                    "type": "video",
                    "title": "镜01视频",
                    "position": {"x": 0, "y": 0},
                    "width": 720,
                    "height": 405,
                    "metadata": {
                        "nodeRole": "result",
                        "storageKey": f"resource:{media_cv.id}",
                        "content": f"/api/v1/canvas-runtime/resources/{media_cv.id}/file",
                        "mimeType": "video/mp4",
                        "durationMs": mp4_meta["duration_ms"],
                    },
                },
                {
                    "id": "vid-2-flf",
                    "type": "video",
                    "title": "镜02首帧接力",
                    "position": {"x": 1600, "y": 0},
                    "width": 720,
                    "height": 405,
                    "metadata": {"nodeRole": "generator", "content": "", "status": "idle"},
                },
                {
                    "id": "ref-img-1",
                    "type": "image",
                    "title": "角色母图",
                    "position": {"x": 800, "y": 500},
                    "width": 720,
                    "height": 405,
                    "metadata": {
                        "nodeRole": "result",
                        "storageKey": f"resource:{extra_ids[0]}",
                        "content": f"/api/v1/canvas-runtime/resources/{extra_ids[0]}/file",
                        "mimeType": "image/png",
                    },
                },
                {
                    "id": "ref-img-2",
                    "type": "image",
                    "title": "场景母图",
                    "position": {"x": 800, "y": 960},
                    "width": 720,
                    "height": 405,
                    "metadata": {
                        "nodeRole": "result",
                        "storageKey": f"resource:{extra_ids[1]}",
                        "content": f"/api/v1/canvas-runtime/resources/{extra_ids[1]}/file",
                        "mimeType": "image/png",
                    },
                },
                {
                    "id": "vid-3-r2v",
                    "type": "video",
                    "title": "镜03多参考R2V",
                    "position": {"x": 1600, "y": 500},
                    "width": 720,
                    "height": 405,
                    "metadata": {"nodeRole": "generator", "content": "", "status": "idle"},
                },
            ],
            "connections": [],
        }
        CanvasService(session)._apply_document(canvas, CanvasDocument.model_validate(doc))
    return {
        "project_id": str(project.id),
        "canvas_id": canvas_key,
        "extra_refs": extra_ids,
        "video_model_id": video_model_id,
    }


def test_extract_video_frame_and_dual_channel_handoff_in_standard_and_canvas(harness_workspace):
    factory, _, text_model = harness_workspace
    settings = Settings(agent_enabled=True, auth_enabled=True)
    configured = (factory, settings, text_model)
    storage = MinioStorage(settings)
    files = StorageService(storage, settings)
    uploaded_locators: list[str] = []

    mp4_bytes = _make_sample_mp4(settings)
    with TemporaryDirectory(prefix="probe-mp4-") as directory:
        probe_path = Path(directory) / "clip.mp4"
        probe_path.write_bytes(mp4_bytes)
        mp4_meta = VideoRenderer(settings).probe(probe_path)

    try:
        std_ids = _seed_standard_project(factory, files, mp4_bytes, mp4_meta, uploaded_locators)
        _, std_accepted = _new_task(configured)
        with factory.begin() as session:
            actor = task_actor()
            session.info["actor"] = actor
            task = session.get(AgentTask, int(std_accepted.task.id))
            task.execution_target = {
                "mode": "standard",
                "project_id": std_ids["project_id"],
                "workspace_id": std_ids["workspace_id"],
                "episode_id": std_ids["episode_id"],
            }
            task.effective_state = {
                **(task.effective_state or {}),
                "standard_workspace_scope": True,
            }
            dao = AssistantContextDAO(session)
            task.context_snapshot = {
                "schema_version": 2,
                "subjects": [
                    freeze_subject(
                        dao,
                        actor.user_id,
                        TaskSubjectReference.model_validate(
                            {
                                "project_id": std_ids["project_id"],
                                "workspace_id": std_ids["workspace_id"],
                                "episode_id": std_ids["episode_id"],
                                "source_kind": "project",
                                "source_id": std_ids["project_id"],
                                "kind": "shot",
                                "id": std_ids["shot2_id"],
                                "revision": std_ids["shot2_version"],
                            }
                        ),
                    )
                ],
            }

        std_captured = {}

        def std_1(_body):
            return calls(
                (
                    "c_enable",
                    "runtime__enable_tools",
                    {
                        "tools": [
                            "workbench__extract_video_frame",
                            "workbench__read_image_content",
                            "workbench__submit_generation_batch",
                        ]
                    },
                )
            )

        def std_2(_body):
            return calls(
                (
                    "c_extract",
                    "workbench__extract_video_frame",
                    {
                        "project_id": std_ids["project_id"],
                        "source_kind": "shot_video",
                        "shot_id": std_ids["shot1_id"],
                        "frame_position": "last",
                        "offset_ms": 100,
                    },
                )
            )

        def std_3(body):
            ext = _tool_result(body, "c_extract")
            std_captured["extracted"] = ext
            if "media_id" not in ext:
                return {"text": f"extract_failed: {ext}"}
            return calls(
                (
                    "c_read",
                    "workbench__read_image_content",
                    {
                        "project_id": std_ids["project_id"],
                        "target_kind": "project_media",
                        "target_id": ext["media_id"],
                        "media_id": ext["media_id"],
                        "purpose": "核对抽出的尾帧是否清晰无拖影",
                    },
                )
            )

        def std_4(body):
            ext = std_captured["extracted"]
            read_res = _tool_result(body, "c_read")
            std_captured["read"] = read_res
            return calls(
                (
                    "c_submit",
                    "workbench__submit_generation_batch",
                    {
                        "project_id": std_ids["project_id"],
                        "requests": [
                            {
                                "target_kind": "shot_video",
                                "target_id": std_ids["shot2_id"],
                                "row_version": std_ids["shot2_version"],
                                "model_config_id": std_ids["video_model_id"],
                                "model_version": std_ids["video_model_version"],
                                "prompt": "人物顺势转身走向木桌并伸手拿起信封",
                                "first_frame_media_id": ext["media_id"],
                                "duration_ms": 5000,
                                "resolution": "720p",
                            }
                        ],
                    },
                )
            )

        def std_5(body):
            std_captured["submit"] = _tool_result(body, "c_submit")
            return {"text": "标准工作台尾帧提取与首帧接力已受理"}

        AgentRuntime(
            factory,
            settings,
            transport=RuntimeTransport(
                [std_1, std_2, std_3, std_4, std_5], title_reply={"text": "标准尾帧测试"}
            ),
        ).execute(int(std_accepted.run.id), 1)
        with factory() as session:
            run = session.get(AgentRun, int(std_accepted.run.id))
            assert run.status == "succeeded", run.error
        ext = std_captured.get("extracted", {})
        assert ext.get("width") == 320 and ext.get("height") == 180, std_captured
        assert 1000 <= ext["extracted_at_ms"] <= 1200, ext
        assert std_captured.get("read", {}).get("media_id") == ext["media_id"], std_captured
        sub = std_captured.get("submit", {})
        assert sub.get("admitted") is True and len(sub.get("items", [])) == 1, std_captured
        with factory() as session:
            ext_media = session.get(MediaFile, int(ext["media_id"]))
            assert ext_media is not None
            uploaded_locators.append(ext_media.storage_locator)

        # Canvas flow: extract frame + create image node + read + submit FLF & 3-ref R2V
        canvas_ids = _seed_canvas_project(
            factory, files, mp4_bytes, mp4_meta, std_ids["video_model_id"], uploaded_locators
        )
        _, cv_accepted = _new_task(configured)
        with factory.begin() as session:
            actor = task_actor()
            session.info["actor"] = actor
            task = session.get(AgentTask, int(cv_accepted.task.id))
            task.execution_target = {
                "mode": "infinite_canvas",
                "project_id": canvas_ids["project_id"],
                "canvas_id": canvas_ids["canvas_id"],
            }
            dao = AssistantContextDAO(session)
            frozen_cv = [
                freeze_subject(
                    dao,
                    actor.user_id,
                    TaskSubjectReference.model_validate(
                        {
                            "project_id": canvas_ids["project_id"],
                            "source_kind": "canvas",
                            "source_id": canvas_ids["canvas_id"],
                            "kind": "node",
                            "id": nid,
                            "revision": "1",
                        }
                    ),
                )
                for nid in ("vid-1", "vid-2-flf", "vid-3-r2v", "ref-img-1", "ref-img-2")
            ]
            cv_versions = {item["id"]: item["write_versions"] for item in frozen_cv}
            task.context_snapshot = {"schema_version": 2, "subjects": frozen_cv}

        cv_captured = {}

        def cv_1(_body):
            return calls(
                (
                    "cc_enable",
                    "runtime__enable_tools",
                    {
                        "tools": [
                            "workbench__extract_video_frame",
                            "workbench__read_image_content",
                            "workbench__submit_generation_batch",
                        ]
                    },
                )
            )

        def cv_2(_body):
            return calls(
                (
                    "cc_extract",
                    "workbench__extract_video_frame",
                    {
                        "project_id": canvas_ids["project_id"],
                        "source_kind": "canvas_node",
                        "canvas_id": canvas_ids["canvas_id"],
                        "node_id": "vid-1",
                        "frame_position": "last",
                        "offset_ms": 80,
                        "create_canvas_node": True,
                    },
                )
            )

        def cv_3(body):
            ext = _tool_result(body, "cc_extract")
            cv_captured["extracted"] = ext
            if "node_id" not in ext:
                return {"text": f"canvas_extract_failed: {ext}"}
            return calls(
                (
                    "cc_read",
                    "workbench__read_image_content",
                    {
                        "project_id": canvas_ids["project_id"],
                        "target_kind": "canvas_node",
                        "target_id": ext["node_id"],
                        "canvas_id": canvas_ids["canvas_id"],
                        "media_id": ext["media_id"],
                        "purpose": "检查画布尾帧图片节点像素",
                    },
                )
            )

        def cv_4(body):
            ext = cv_captured["extracted"]
            cv_captured["read"] = _tool_result(body, "cc_read")
            return calls(
                (
                    "cc_submit",
                    "workbench__submit_generation_batch",
                    {
                        "project_id": canvas_ids["project_id"],
                        "canvas_id": canvas_ids["canvas_id"],
                        "requests": [
                            {
                                "target_kind": "node",
                                "target_id": "vid-2-flf",
                                "row_version": cv_versions["vid-2-flf"]["row_version"],
                                "private_revision": cv_versions["vid-2-flf"]["private_revision"],
                                "media_kind": "video",
                                "model_config_id": canvas_ids["video_model_id"],
                                "model_version": std_ids["video_model_version"],
                                "prompt": "顺势推进至人物面部特写",
                                "first_frame_media_id": ext["media_id"],
                            },
                            {
                                "target_kind": "node",
                                "target_id": "vid-3-r2v",
                                "row_version": cv_versions["vid-3-r2v"]["row_version"],
                                "private_revision": cv_versions["vid-3-r2v"]["private_revision"],
                                "media_kind": "video",
                                "model_config_id": canvas_ids["video_model_id"],
                                "model_version": std_ids["video_model_version"],
                                "prompt": (
                                    "以 @图片1 为开场画面，@图片2 为角色外貌，@图片3 为场景空间。"
                                ),
                                "video_operation": "reference_to_video",
                                "reference_media_ids": [
                                    ext["media_id"],
                                    *canvas_ids["extra_refs"],
                                ],
                            },
                        ],
                    },
                )
            )

        def cv_5(body):
            cv_captured["submit"] = _tool_result(body, "cc_submit")
            return {"text": "画布尾帧建点与双通道生成均已受理"}

        AgentRuntime(
            factory,
            settings,
            transport=RuntimeTransport(
                [cv_1, cv_2, cv_3, cv_4, cv_5], title_reply={"text": "画布尾帧测试"}
            ),
        ).execute(int(cv_accepted.run.id), 1)
        with factory() as session:
            run = session.get(AgentRun, int(cv_accepted.run.id))
            assert run.status == "succeeded", run.error
        cv_ext = cv_captured.get("extracted", {})
        assert str(cv_ext.get("node_id", "")).startswith("assistant-"), cv_captured
        assert cv_captured.get("read", {}).get("media_id") == cv_ext["media_id"], cv_captured
        cv_sub = cv_captured.get("submit", {})
        assert cv_sub.get("admitted") is True and len(cv_sub.get("items", [])) == 2, cv_captured
        with factory() as session:
            m2 = session.get(MediaFile, int(cv_ext["media_id"]))
            assert m2 is not None
            uploaded_locators.append(m2.storage_locator)

        # Verify actual extracted PNG bytes are valid via read_business_image_bytes
        identity = BusinessInvocation(
            actor=task_actor(),
            source="assistant",
            request_id="verify-frame-bytes",
            scope=InvocationScope(
                project_ids=frozenset({int(std_ids["project_id"])}),
                tool_names=frozenset({"workbench__read_image_content"}),
                subject_policy="selected",
                allowed_subjects={},
                extracted_media_ids=frozenset({int(std_captured["extracted"]["media_id"])}),
            ),
        )
        img_bytes, mime = read_business_image_bytes(
            factory,
            identity,
            ReadImageContent.model_validate(
                {
                    "project_id": std_ids["project_id"],
                    "target_kind": "project_media",
                    "target_id": std_captured["extracted"]["media_id"],
                    "media_id": std_captured["extracted"]["media_id"],
                    "purpose": "校验抽帧字节",
                }
            ),
            storage,
        )
        assert mime == "image/png"
        with Image.open(io.BytesIO(img_bytes)) as parsed:
            assert parsed.size == (320, 180)
    finally:
        for locator in uploaded_locators:
            try:
                files.delete(locator)
            except Exception:
                pass
        storage.close()
