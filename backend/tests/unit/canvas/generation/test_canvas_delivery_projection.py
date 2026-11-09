"""画布只暴露传输进度，不改变任务或已确认结果的身份。"""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from short_drama.schemas.canvas.generation.tasks.task_runtime import CanvasRuntimeTaskRead
from short_drama.service.canvas.generation.generation import CanvasGenerationService


def task_projection(status, manifest, results=(), *, kind="image", adapter="openai_images.v1"):
    now = datetime(2026, 11, 9)
    task = SimpleNamespace(
        id=11,
        status=status,
        next_action="save",
        service_type=kind,
        error={"code": "download_failed"} if status == "failed" else None,
        retry_of_id=None,
        cancel_requested=False,
        locked_until=None,
        created_at=now,
        updated_at=now,
        started_at=now,
        finished_at=now if status in {"succeeded", "failed"} else None,
    )
    record = SimpleNamespace(
        status="succeeded",
        adapter=adapter,
        provider_task_id="provider-task",
        response_data={} if manifest is None else {"media_manifest": manifest},
        request_data={
            "canvas_request": {
                "type": f"canvas_{kind}",
                "operation": kind,
                "prompt": "source prompt",
                "input": {"metadata": {"clientOperationId": "same-operation"}},
            }
        },
        config_snapshot={"provider": "openai", "model_key": "image-model"},
    )
    service = object.__new__(CanvasGenerationService)
    service.runtime = SimpleNamespace(records=lambda identifier: [record])
    service.tasks = SimpleNamespace(materialize_locked=lambda *_args: list(results))
    return service._project(
        SimpleNamespace(source_key="source-canvas"),
        task,
        SimpleNamespace(
            client_operation_id="same-operation", node_key="result", source_node_key="source"
        ),
    )


def archived(index, kind="image"):
    return SimpleNamespace(
        result_index=index,
        kind=kind,
        content_json={
            "content": f"/api/v1/canvas-runtime/resources/{index}/file",
            "storageKey": f"resource:{index}",
            "bytes": 100,
            "mimeType": {"image": "image/png", "video": "video/mp4", "audio": "audio/mpeg"}[kind],
            "assetId": f"generation-asset-{index}",
        },
    )


def entry(index, phase, downloaded, uploaded, total):
    return {
        "output_index": index,
        "asset_id": f"private-asset-{index}",
        "source_cipher": "private-cipher",
        "locator": "https://private.example/signed",
        "transfer": {
            "phase": phase,
            "downloaded_bytes": downloaded,
            "uploaded_bytes": uploaded,
            "total_bytes": total,
            "etag": '"private-etag"',
            "source_hash": "private-fingerprint",
            "parts": [{"key": "private-storage-key", "size": uploaded}],
            "lease_token": "private-lease",
        },
    }


def test_running_delivery_projects_actual_bytes_for_each_output_and_null_total():
    value = task_projection(
        "running",
        [
            entry(1, "download", 37, 0, None),
            entry(3, "upload", 90, 60, 120),
            {"output_index": 4, "asset_id": "without-progress"},
            entry(5, "verify", 100, 100, 100),
        ],
    )
    expected = [
        {
            "outputIndex": 0,
            "phase": "download",
            "downloadedBytes": 37,
            "uploadedBytes": 0,
            "totalBytes": None,
        },
        {
            "outputIndex": 2,
            "phase": "upload",
            "downloadedBytes": 90,
            "uploadedBytes": 60,
            "totalBytes": 120,
        },
        {
            "outputIndex": 4,
            "phase": "verify",
            "downloadedBytes": 100,
            "uploadedBytes": 100,
            "totalBytes": 100,
        },
    ]
    assert value["status"] == "running"
    assert value["resultState"] == "PENDING_MATERIALIZATION" and value["outputs"] == []
    assert value["delivery"] == expected
    encoded = CanvasRuntimeTaskRead.model_validate(value).model_dump(
        by_alias=True, exclude_none=True
    )
    assert encoded["delivery"] == expected


@pytest.mark.parametrize("manifest", [None, [], [{"output_index": 1, "asset_id": "pending"}]])
def test_absent_transfer_does_not_fabricate_progress(manifest):
    value = task_projection("running", manifest)
    assert value["delivery"] == []
    assert value["outputs"] == []


@pytest.mark.parametrize("status", ["failed", "succeeded"])
def test_terminal_task_keeps_status_and_archived_output_identity(status):
    first_phase = "upload" if status == "failed" else "complete"
    first_downloaded, first_uploaded = (45, 20) if status == "failed" else (100, 100)
    indices = [1] if status == "failed" else [0, 1]
    value = task_projection(
        status,
        [
            entry(1, first_phase, first_downloaded, first_uploaded, 100),
            entry(2, "complete", 100, 100, 100),
        ],
        results=[archived(index) for index in indices],
    )
    assert value["status"] == status
    assert value["resultState"] == "READY"
    assert value["outputs"] == [
        {
            "outputIndex": index,
            "mediaType": "image",
            "materializedAssetId": f"generation-asset-{index}",
        }
        for index in indices
    ]
    assert value["delivery"] == [
        {
            "outputIndex": 0,
            "phase": first_phase,
            "downloadedBytes": first_downloaded,
            "uploadedBytes": first_uploaded,
            "totalBytes": 100,
        },
        {
            "outputIndex": 1,
            "phase": "complete",
            "downloadedBytes": 100,
            "uploadedBytes": 100,
            "totalBytes": 100,
        },
    ]


@pytest.mark.parametrize("status", ["running", "failed", "succeeded"])
def test_sparse_video_outputs_keep_their_own_resources_in_every_task_state(status):
    value = task_projection(
        status,
        [],
        results=[archived(2, "video"), archived(0, "video")],
        kind="video",
        adapter="kling_video.v1",
    )

    body = json.loads(value["resultJson"])
    assert value["status"] == status and value["resultState"] == "READY"
    assert "video" not in body
    assert [(item["outputIndex"], item["storageKey"]) for item in body["videos"]] == [
        (2, "resource:2"),
        (0, "resource:0"),
    ]
    assert [item["materializedAssetId"] for item in value["outputs"]] == [
        "generation-asset-2",
        "generation-asset-0",
    ]


def test_runninghub_mixed_outputs_keep_video_in_same_array_contract():
    from short_drama.ai.adapters.runninghub.adapters import RUNNINGHUB_VIDEO

    value = task_projection(
        "succeeded",
        [],
        results=[archived(1), archived(3, "video"), archived(5, "audio")],
        kind="video",
        adapter=RUNNINGHUB_VIDEO,
    )

    body = json.loads(value["resultJson"])
    assert body["mode"] == "audio"
    assert body["images"][0]["outputIndex"] == 1
    assert [(item["outputIndex"], item["storageKey"]) for item in body["videos"]] == [
        (3, "resource:3")
    ]
    assert body["audio"]["outputIndex"] == 5 and "video" not in body


def test_ignored_runninghub_output_is_not_reported_as_still_verifying():
    ignored = entry(1, "verify", 100, 100, 100)
    ignored["ignored"] = True
    delivered = entry(2, "complete", 100, 100, 100)
    value = task_projection("succeeded", [ignored, delivered], results=[archived(1)])
    assert value["delivery"] == [
        {
            "outputIndex": 1,
            "phase": "complete",
            "downloadedBytes": 100,
            "uploadedBytes": 100,
            "totalBytes": 100,
        }
    ]
