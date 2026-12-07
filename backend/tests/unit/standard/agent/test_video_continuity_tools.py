"""Unit tests for Phase 1.5 video frame extraction and Seedance 2.5 dual-channel contracts."""

import pytest
from pydantic import ValidationError

from short_drama.ai.adapters.video.ark_video import ark_video_item, build_ark_video
from short_drama.ai.adapters.video.video_adapters import image_roles
from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.assistant.operations.image import ReadImageContent
from short_drama.schemas.assistant.operations.media import (
    AssistantCanvasMediaRequest,
    AssistantShotVideoRequest,
)
from short_drama.schemas.assistant.operations.video_frame import ExtractVideoFrame
from short_drama.service.assistant.operations.canvas_media import _canvas_media_channel
from short_drama.service.assistant.operations.video_frame import resolve_target_timestamp_ms


def test_extract_video_frame_schema_and_timestamp_resolution():
    shot_req = ExtractVideoFrame.model_validate(
        {"project_id": "10", "source_kind": "shot_video", "shot_id": "20"}
    )
    assert shot_req.frame_position == "last"
    assert shot_req.offset_ms == 80

    canvas_req = ExtractVideoFrame.model_validate(
        {
            "project_id": "10",
            "source_kind": "canvas_node",
            "canvas_id": "canvas-1",
            "node_id": "video-1",
            "frame_position": "timestamp",
            "timestamp_ms": 1500,
            "create_canvas_node": True,
            "node_title": "镜01 · 1.5s 抽帧",
        }
    )
    assert canvas_req.timestamp_ms == 1500

    for bad in (
        {"project_id": "10", "source_kind": "shot_video", "canvas_id": "c1", "node_id": "n1"},
        {"project_id": "10", "source_kind": "canvas_node", "shot_id": "20"},
        {
            "project_id": "10",
            "source_kind": "shot_video",
            "shot_id": "20",
            "frame_position": "timestamp",
        },
        {
            "project_id": "10",
            "source_kind": "shot_video",
            "shot_id": "20",
            "frame_position": "last",
            "timestamp_ms": 500,
        },
    ):
        with pytest.raises(ValidationError):
            ExtractVideoFrame.model_validate(bad)

    assert resolve_target_timestamp_ms(5000, "first", 80, None) == 0
    assert resolve_target_timestamp_ms(5000, "last", 80, None) == 4920
    assert resolve_target_timestamp_ms(5000, "last", 0, None) == 4960
    assert resolve_target_timestamp_ms(50, "last", 120, None) == 0
    assert resolve_target_timestamp_ms(5000, "timestamp", 80, 2400) == 2400
    with pytest.raises(WorkflowError, match="超过视频时长"):
        resolve_target_timestamp_ms(5000, "timestamp", 80, 6000)


def test_read_image_content_supports_project_media_for_extracted_frames():
    req = ReadImageContent.model_validate(
        {
            "project_id": "10",
            "target_kind": "project_media",
            "target_id": "99",
            "media_id": "99",
            "purpose": "核对抽出尾帧的姿态与光线是否清晰",
        }
    )
    assert req.target_kind == "project_media"
    assert req.media_id == 99

    for bad in (
        {"target_id": "98", "media_id": "99"},
        {"target_id": "99", "media_id": "99", "canvas_id": "c1"},
        {"target_id": "99", "media_id": "99", "group_id": "1", "item_id": "2"},
    ):
        with pytest.raises(ValidationError):
            ReadImageContent.model_validate(
                {
                    "project_id": "10",
                    "target_kind": "project_media",
                    "purpose": "检查尾帧",
                    **bad,
                }
            )


def test_shot_video_dual_channel_mutual_exclusion_and_seedance_25_limits():
    base = {
        "target_kind": "shot_video",
        "target_id": "100",
        "row_version": "1",
        "model_config_id": "200",
        "model_version": "1",
        "prompt": "人物缓缓抬头看向门口",
    }
    first_only = AssistantShotVideoRequest.model_validate(
        {**base, "first_frame_media_id": "501", "duration_ms": 5000, "resolution": "1080p"}
    )
    assert first_only.first_frame_media_id == 501
    assert first_only.duration_ms == 5000

    first_last = AssistantShotVideoRequest.model_validate(
        {**base, "first_frame_media_id": "501", "last_frame_media_id": "502"}
    )
    assert first_last.last_frame_media_id == 502

    many_refs = AssistantShotVideoRequest.model_validate(
        {**base, "reference_media_ids": [str(i) for i in range(1, 13)]}
    )
    assert len(many_refs.reference_media_ids) == 12

    for bad in (
        {"last_frame_media_id": "502"},
        {"first_frame_media_id": "501", "reference_media_ids": ["503"]},
        {"first_frame_media_id": "501", "native_dialogue_version": "1"},
        {"duration_ms": 5500},
    ):
        with pytest.raises(ValidationError):
            AssistantShotVideoRequest.model_validate({**base, **bad})


def test_canvas_media_dual_channel_mapping_matches_seedance_25_adapter():
    base = {
        "target_kind": "node",
        "target_id": "video-shot-2",
        "row_version": "1",
        "private_revision": "0",
        "media_kind": "video",
        "model_config_id": "200",
        "model_version": "1",
        "prompt": "镜头跟随角色转身推门",
    }

    flf = AssistantCanvasMediaRequest.model_validate(
        {**base, "first_frame_media_id": "701", "last_frame_media_id": "702"}
    )
    op, refs, meta = _canvas_media_channel(flf)
    assert op == "image_to_video"
    assert meta["videoStartFrameNodeId"] == "frame:first"
    assert meta["videoEndFrameNodeId"] == "frame:last"
    roles = image_roles(
        {
            "operation": op,
            "metadata": meta,
            "referenceImages": refs,
            "referenceVideos": [],
            "referenceAudios": [],
        },
        "doubao-seedance-2-5-260128",
    )
    assert roles == ["first_frame", "last_frame"]

    r2v = AssistantCanvasMediaRequest.model_validate(
        {**base, "reference_media_ids": ["701", "702", "703"]}
    )
    op2, refs2, meta2 = _canvas_media_channel(r2v)
    assert op2 == "reference_to_video"
    assert "videoStartFrameNodeId" not in meta2
    roles2 = image_roles(
        {
            "operation": op2,
            "metadata": meta2,
            "referenceImages": refs2,
            "referenceVideos": [],
            "referenceAudios": [],
        },
        "doubao-seedance-2-5-260128",
    )
    assert roles2 == ["reference_image", "reference_image", "reference_image"]

    snapshot = {"model_key": "doubao-seedance-2-5-260128", "base_url": "https://ark.example/api/v3"}
    _, _, body = build_ark_video(
        snapshot,
        "以 @图片1 为开场，@图片2 为角色外貌，@图片3 为场景空间。",
        [
            ark_video_item("image", "reference_image", f"https://img.example/{i}.png")
            for i in range(3)
        ],
        {"duration": 6, "resolution": "720p", "ratio": "16:9"},
        operation="reference_to_video",
    )
    assert body["omni_reference_task_type"] == "reference"

    for bad in (
        {"first_frame_media_id": "701", "reference_media_ids": ["702"]},
        {"first_frame_media_id": "701", "video_operation": "reference_to_video"},
        {"last_frame_media_id": "702"},
        {"video_operation": "image_to_video", "reference_media_ids": ["701", "702", "703"]},
        {"video_operation": "reference_to_video"},
        {"video_operation": "text_to_video", "reference_media_ids": ["701"]},
    ):
        with pytest.raises(ValidationError):
            AssistantCanvasMediaRequest.model_validate({**base, **bad})


def test_extracted_video_frame_receipt_is_visible_in_business_outputs():
    from types import SimpleNamespace

    from short_drama.agent.context.business_scope import _extracted_media_ids
    from short_drama.agent.context.delegation_results import BUSINESS_OUTPUT_TOOLS
    from short_drama.agent.tools.contracts import EXTRACT_VIDEO_FRAME_TOOL

    assert EXTRACT_VIDEO_FRAME_TOOL in BUSINESS_OUTPUT_TOOLS
    prior = [
        SimpleNamespace(
            tool_name=EXTRACT_VIDEO_FRAME_TOOL,
            result={"project_id": "10", "workspace_id": "20", "media_id": "301"},
        ),
        SimpleNamespace(
            tool_name=EXTRACT_VIDEO_FRAME_TOOL,
            result={"project_id": "10", "workspace_id": "99", "media_id": "302"},
        ),
        SimpleNamespace(
            tool_name=EXTRACT_VIDEO_FRAME_TOOL,
            result={"project_id": "10", "canvas_id": "c1", "node_id": "n1", "media_id": "303"},
        ),
    ]
    assert _extracted_media_ids(prior, "10", {}, {"mode": "standard", "workspace_id": "20"}) == {
        301
    }
    snaps = {"canvas_node:n1": {"media": []}}
    assert _extracted_media_ids(prior, "10", snaps, {"mode": "infinite_canvas"}) == {301, 302, 303}
    assert snaps["canvas_node:n1"]["media"] == [{"kind": "image", "media_id": "303"}]


def test_shot_video_request_supports_saved_settings_version_and_validates_explicit_mode():
    draft_bound = AssistantShotVideoRequest.model_validate(
        {
            "target_kind": "shot_video",
            "target_id": "100",
            "row_version": "1",
            "expected_settings_version": "3",
        }
    )
    assert draft_bound.expected_settings_version == 3
    assert draft_bound.prompt is None
    assert draft_bound.model_config_id is None

    for bad in (
        {"target_kind": "shot_video", "target_id": "100", "row_version": "1"},
        {
            "target_kind": "shot_video",
            "target_id": "100",
            "row_version": "1",
            "model_config_id": "200",
            "prompt": "缺少 model_version",
        },
        {
            "target_kind": "shot_video",
            "target_id": "100",
            "row_version": "1",
            "expected_settings_version": "2",
            "model_config_id": "200",
        },
    ):
        with pytest.raises(ValidationError):
            AssistantShotVideoRequest.model_validate(bad)


def test_generation_status_reports_shot_video_target_kind_and_error_diagnostics():
    from types import SimpleNamespace

    from short_drama.service.assistant.operations.media import _generation_status

    task = SimpleNamespace(
        id=900,
        service_type="video",
        status="failed",
        error={
            "code": "provider_endpoint",
            "http_status": 404,
            "provider_code": "InvalidEndpointOrModel.NotFound",
            "message": "模型接口不可达或模型 ID 无效（HTTP 404 / InvalidEndpointOrModel.NotFound）",
        },
    )
    record = SimpleNamespace(
        status="failed",
        config_snapshot={"business_media": {"kind": "shot", "id": "401", "project_id": "10"}},
        request_data={"source": {"scene": "shot_video", "shot_id": "401", "project_id": "10"}},
    )
    status = _generation_status(None, task, record, None, [])
    assert status["target_kind"] == "shot_video"
    assert status["media_kind"] == "video"
    assert status["error"] == {
        "code": "provider_endpoint",
        "http_status": 404,
        "provider_code": "InvalidEndpointOrModel.NotFound",
        "message": "模型接口不可达或模型 ID 无效（HTTP 404 / InvalidEndpointOrModel.NotFound）",
    }


def test_transport_safe_provider_code_extracts_ascii_code_and_blocks_secrets():
    from short_drama.ai.gateway.transport_client import _extract_safe_provider_code
    from short_drama.ai.types import GenerationError
    from short_drama.service.generations.execution.settlement import _safe_error_message

    body = b'{"error":{"code":"InvalidEndpointOrModel.NotFound","message":"https://secret.url"}}'
    assert _extract_safe_provider_code(body, "sk-secret") == "InvalidEndpointOrModel.NotFound"
    assert _extract_safe_provider_code(b'{"error":{"code":"sk-secret-leak"}}', "sk-secret") is None
    assert _extract_safe_provider_code(b'{"error":{"code":"contains spaces"}}', "") is None
    err = GenerationError(
        "provider_endpoint",
        http_status=404,
        provider_code="InvalidEndpointOrModel.NotFound",
    )
    assert "InvalidEndpointOrModel.NotFound" not in str(err)
    assert "InvalidEndpointOrModel.NotFound" in _safe_error_message(err)
    assert "HTTP 404" in _safe_error_message(err)


def test_conversation_skill_inheritance_carries_active_loaded_and_respects_release(monkeypatch):
    from types import SimpleNamespace

    from short_drama.service.assistant.tasks.messages import TaskMessageOperations

    prior_task = SimpleNamespace(id=10, selected_skills=[{"id": "kept-manual"}])
    operations = [
        SimpleNamespace(
            tool_name="runtime__load_skill",
            result={
                "activation_record": {
                    "id": "act-1",
                    "skill": {"id": "studio.v1", "content_version": "1"},
                }
            },
        ),
        SimpleNamespace(
            tool_name="runtime__load_skill",
            result={
                "activation_record": {
                    "id": "act-2",
                    "skill": {"id": "released.v1", "content_version": "1"},
                }
            },
        ),
        SimpleNamespace(
            tool_name="runtime__release_skill",
            result={"activation_id": "act-2"},
        ),
    ]

    class FakeSession:
        def scalar(self, *_args, **_kwargs):
            return prior_task

        def scalars(self, *_args, **_kwargs):
            return SimpleNamespace(all=lambda: operations)

    monkeypatch.setattr(
        "short_drama.agent.skill.progressive.freeze_catalog_locked",
        lambda *_args, **_kwargs: [
            {
                "id": "kept-manual",
                "name": "手动方法",
                "content_version": "1",
                "modes": ["standard"],
                "issues": [],
            },
            {
                "id": "studio.v1",
                "name": "短剧全流程导演",
                "content_version": "2",
                "modes": ["standard", "infinite_canvas"],
                "issues": [],
            },
            {
                "id": "released.v1",
                "name": "已释放方法",
                "content_version": "1",
                "modes": ["standard"],
                "issues": [],
            },
        ],
    )
    ops = object.__new__(TaskMessageOperations)
    ops.session = FakeSession()
    ops.settings = None
    ops.tool_lookup = None
    inherited = ops._inherit_conversation_skills_locked(
        SimpleNamespace(id=1, owner_user_id=7),
        SimpleNamespace(mode="standard"),
    )
    assert [item["id"] for item in inherited] == ["kept-manual", "studio.v1"]
    assert inherited[1]["content_version"] == "2"
