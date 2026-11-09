"""原画布以 submission_unknown 区分待核对提交，不能显示普通失败重试。"""

from datetime import datetime
from types import SimpleNamespace

import pytest

from short_drama.service.canvas.generation.generation import CanvasGenerationService
from short_drama.service.canvas.generation.tasks.task_outputs import delivery_indices
from short_drama.service.canvas.models.model_test import CanvasModelTestService
from short_drama.service.generations.admission.task_policy import can_retry


def fixture(status="unknown", task_status="failed", action="submit"):
    now = datetime(2026, 10, 6)
    task = SimpleNamespace(
        id=11,
        status=task_status,
        next_action=action,
        service_type="video",
        error={"code": "provider_acceptance_unknown"} if status == "unknown" else None,
        retry_of_id=None,
        cancel_requested=False,
        locked_until=None,
        created_at=now,
        updated_at=now,
        started_at=now,
        finished_at=now,
    )
    record = SimpleNamespace(
        status=status,
        provider_task_id=None,
        response_data={},
        request_data={
            "canvas_request": {
                "type": "canvas_video",
                "operation": "text_to_video",
                "prompt": "source prompt",
                "input": {"metadata": {"clientOperationId": "same-operation"}},
            }
        },
        config_snapshot={"provider": "openai", "model_key": "video-model"},
    )
    return task, record


def project(kind, task, record):
    if kind == "canvas":
        service = object.__new__(CanvasGenerationService)
        service.runtime = SimpleNamespace(records=lambda identifier: [record])
        service.tasks = SimpleNamespace(materialize_locked=lambda *_args: [])
        return service._project(
            SimpleNamespace(source_key="source-canvas"),
            task,
            SimpleNamespace(
                client_operation_id="same-operation", node_key="result", source_node_key="source"
            ),
        )
    service = object.__new__(CanvasModelTestService)
    service._require = lambda *args, **kwargs: task
    service._project_locked = lambda identifier: {
        "result": None,
        "error": "Submission requires verification",
        "errorCode": "provider_acceptance_unknown",
        "canCancel": False,
    }
    service.generation = SimpleNamespace(
        record_dao=SimpleNamespace(for_task=lambda identifier: [record])
    )
    return service.runtime_locked(task.id)


@pytest.mark.parametrize("kind", ["canvas", "model-test"])
def test_unknown_submission_projects_original_uncertain_stage_and_blocks_actions(kind):
    task, record = fixture()
    value = project(kind, task, record)
    assert value["status"] == "failed"
    assert value["stage"] == "submission_unknown"
    assert value["errorCode"] == "provider_acceptance_unknown"
    assert value["canRetry"] is False and value["canResume"] is False
    assert value["canCancel"] is False and value["providerRequestId"] is None


@pytest.mark.parametrize("kind", ["canvas", "model-test"])
@pytest.mark.parametrize(
    "task_status,record_status,action,expected",
    [
        ("failed", "failed", "submit", "failed"),
        ("queued", "prepared", "submit", "queued"),
        ("running", "sent", "poll", "generating"),
        ("running", "succeeded", "save", "saving"),
        ("cancelled", "failed", "submit", "cancelled"),
    ],
)
def test_known_failures_and_active_tasks_keep_existing_stage(
    kind, task_status, record_status, action, expected
):
    task, record = fixture(record_status, task_status, action)
    assert project(kind, task, record)["stage"] == expected


@pytest.mark.parametrize(
    "adapter",
    [
        "canvas_openai_videos.v1",
        "canvas_newapi_video_generations.v1",
    ],
)
def test_generated_canvas_video_cannot_create_paid_retry_after_download_failure(adapter):
    task, record = fixture("succeeded", "failed", "save")
    task.error = {"code": "download_failed"}
    record.provider_task_id = "already-paid-original-video"
    record.adapter = adapter
    record.request_data["source"] = {"scene": "canvas_node"}
    assert can_retry(task, record) is False


@pytest.mark.parametrize("scene", ["standard", "canvas_model_test"])
def test_canvas_download_guard_does_not_change_other_scene_retry_policy(scene):
    task, record = fixture("succeeded", "failed", "save")
    record.provider_task_id = "original-video"
    record.adapter = "canvas_openai_videos.v1"
    record.request_data["source"] = {"scene": scene}
    assert can_retry(task, record) is True


@pytest.mark.parametrize("later", ["saved-video", "ignored"])
def test_runninghub_waits_for_later_unknown_types_before_selecting_last_video(later):
    task = SimpleNamespace(status="running", service_type="video")
    manifest = [
        {"output_index": 1, "asset_id": "101", "media_type": "video", "saved": True},
        {"output_index": 2, "asset_id": "102", "media_type": "image", "saved": True},
        {"output_index": 3, "asset_id": "103", "media_type": "image"},
        {"output_index": 4, "asset_id": "104", "media_type": "audio", "saved": True},
    ]
    record = SimpleNamespace(
        id=9,
        status="succeeded",
        adapter="canvas_runninghub_workflow_video.v1",
        response_data={"media_manifest": manifest},
    )
    rows = [
        (SimpleNamespace(id=101, output_index=1, media_type="video"), object()),
        (SimpleNamespace(id=102, output_index=2, media_type="image"), object()),
        (SimpleNamespace(id=104, output_index=4, media_type="audio"), object()),
    ]
    service = SimpleNamespace(tasks=SimpleNamespace(outputs=lambda _record_id: rows))
    assert delivery_indices(service, task, record) == [1, 3]

    if later == "saved-video":
        manifest[2].update(saved=True, media_type="video")
        rows.insert(2, (SimpleNamespace(id=103, output_index=3, media_type="video"), object()))
        assert delivery_indices(service, task, record) == [1, 2, 3]
    else:
        manifest[2]["ignored"] = True
        assert delivery_indices(service, task, record) == [0, 1, 3]


def test_runninghub_workflow_waits_for_original_first_slot_even_if_later_slot_is_saved():
    task = SimpleNamespace(status="running", service_type="video")
    manifest = [
        {"output_index": 1, "asset_id": "101", "media_type": "video"},
        {"output_index": 2, "asset_id": "102", "media_type": "video", "saved": True},
    ]
    record = SimpleNamespace(
        id=9,
        status="succeeded",
        adapter="canvas_runninghub_workflow.v1",
        response_data={"media_manifest": manifest},
    )
    rows = [(SimpleNamespace(id=102, output_index=2, media_type="video"), object())]
    service = SimpleNamespace(tasks=SimpleNamespace(outputs=lambda _record_id: rows))
    assert delivery_indices(service, task, record) == []
    manifest[0]["saved"] = True
    rows.insert(0, (SimpleNamespace(id=101, output_index=1, media_type="video"), object()))
    assert delivery_indices(service, task, record) == [0]


def test_partial_output_requires_matching_saved_manifest_identity():
    task = SimpleNamespace(status="failed", service_type="image")
    record = SimpleNamespace(
        id=9,
        status="succeeded",
        adapter="openai_image.v1",
        response_data={
            "media_manifest": [
                {"output_index": 1, "asset_id": "101", "media_type": "image", "saved": True},
                {"output_index": 2, "asset_id": "102", "media_type": "image"},
            ]
        },
    )
    rows = [
        (SimpleNamespace(id=999, output_index=1, media_type="image"), object()),
        (SimpleNamespace(id=102, output_index=2, media_type="image"), object()),
    ]
    service = SimpleNamespace(tasks=SimpleNamespace(outputs=lambda _record_id: rows))
    assert delivery_indices(service, task, record) == []
