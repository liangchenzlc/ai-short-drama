"""真实画布任务接口只向本人返回公开传输字段。"""

import json
from copy import deepcopy

import pytest
from sqlalchemy import select

from short_drama.domain import AIGenerationRecord, AsyncTask, MediaAsset, MediaFile
from short_drama.service.base import utcnow
from short_drama.service.canvas.generation.tasks.task_outputs import generated_asset_id
from short_drama.utils.snowflake import next_id
from tests.integration.canvas.document.test_canvas_workspace import actor
from tests.integration.canvas.generation.test_canvas_generation_runtime import TASKS, admit, seed
from tests.integration.standard.identity.test_identity_collaboration import account
from tests.integration.standard.identity.test_identity_collaboration import (
    identity_app as identity_app,
)

pytestmark = pytest.mark.integration


def test_delivery_detail_and_list_are_private_and_preserve_partial_outputs(identity_app):
    owner, user, _, _, request = seed(identity_app, "canvas_delivery_owner", kind="image")
    admitted = admit(owner, request)
    assert admitted["delivery"] == []
    other, other_user = account(identity_app, "canvas_delivery_other")
    other.headers["X-Canvas-Actor"] = other_user["id"]

    with identity_app[1]() as session:
        session.info["actor"] = actor(int(user["id"]))
        with session.begin():
            task = session.get(AsyncTask, int(admitted["id"]))
            record = session.scalar(
                select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
            )
            now = utcnow()
            record.status, record.finished_at = "succeeded", now
            assets = []
            for index in (1, 2):
                media_id, asset_id = next_id(), next_id()
                session.add(
                    MediaFile(
                        id=media_id,
                        project_id=task.project_id,
                        scope_user_id=None,
                        created_by=task.initiated_by,
                        updated_by=task.initiated_by,
                        storage_locator=f"minio://fixture/private-{media_id}",
                        format_code="image/png",
                        byte_size=100,
                        width=64,
                        height=32,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
                session.add(
                    MediaAsset(
                        id=asset_id,
                        record_id=record.id,
                        output_index=index,
                        media_id=media_id,
                        media_type="image",
                        name=f"已归档图片 {index}",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                assets.append(str(asset_id))
            task.status, task.next_action = "running", "save"
            record.response_data = {
                "expected_count": 2,
                "media_manifest": [
                    {
                        "output_index": 1,
                        "asset_id": assets[0],
                        "media_type": "image",
                        "source_cipher": "private-cipher",
                        "locator": "https://private.example/signed",
                        "transfer": {
                            "phase": "download",
                            "downloaded_bytes": 37,
                            "uploaded_bytes": 0,
                            "total_bytes": None,
                            "etag": "private-etag",
                            "source_hash": "private-fingerprint",
                            "parts": [{"key": "private-object-key", "size": 0}],
                            "lease_token": "private-lease",
                        },
                    },
                    {
                        "output_index": 2,
                        "asset_id": assets[1],
                        "media_type": "image",
                        "saved": True,
                        "transfer": {
                            "phase": "complete",
                            "downloaded_bytes": 100,
                            "uploaded_bytes": 100,
                            "total_bytes": 100,
                        },
                    },
                ],
            }

    expected = [
        {
            "outputIndex": 0,
            "phase": "download",
            "downloadedBytes": 37,
            "uploadedBytes": 0,
            "totalBytes": None,
        },
        {
            "outputIndex": 1,
            "phase": "complete",
            "downloadedBytes": 100,
            "uploadedBytes": 100,
            "totalBytes": 100,
        },
    ]
    for status in ("running", "failed", "succeeded"):
        with identity_app[1]() as session:
            session.info["actor"] = actor(int(user["id"]))
            with session.begin():
                task = session.get(AsyncTask, int(admitted["id"]))
                record = session.scalar(
                    select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
                )
                task.status = status
                task.finished_at = utcnow() if status != "running" else None
                task.error = {"code": "download_failed"} if status == "failed" else None
                if status == "succeeded":
                    response_data = deepcopy(record.response_data)
                    first = response_data["media_manifest"][0]
                    first["saved"] = True
                    first["transfer"].update(
                        phase="complete", downloaded_bytes=100, uploaded_bytes=100, total_bytes=100
                    )
                    record.response_data = response_data
        response = owner.get(f"{TASKS}/{admitted['id']}")
        assert response.status_code == 200, response.text
        for secret in (
            "private-cipher",
            "https://private.example/signed",
            "private-etag",
            "private-fingerprint",
            "private-object-key",
            "private-lease",
        ):
            assert secret not in response.text
        current = response.json()
        if status == "succeeded":
            expected[0] = {
                "outputIndex": 0,
                "phase": "complete",
                "downloadedBytes": 100,
                "uploadedBytes": 100,
                "totalBytes": 100,
            }
        assert current["status"] == status and current["resultState"] == "READY"
        assert current["delivery"] == expected
        indices = [0, 1] if status == "succeeded" else [1]
        assert current["outputs"] == [
            {
                "outputIndex": index,
                "mediaType": "image",
                "materializedAssetId": generated_asset_id(admitted["id"], index),
            }
            for index in indices
        ]
        listed = owner.get(TASKS)
        assert listed.status_code == 200, listed.text
        assert (
            next(item for item in listed.json() if item["id"] == admitted["id"])["delivery"]
            == expected
        )
        assert other.get(f"{TASKS}/{admitted['id']}").status_code == 404
        assert all(item["id"] != admitted["id"] for item in other.get(TASKS).json())


def test_video_http_projection_preserves_sparse_outputs_when_task_fails(identity_app):
    owner, user, _, _, request = seed(identity_app, "canvas_sparse_videos", kind="video")
    admitted = admit(owner, request)
    media = {}
    with identity_app[1]() as session:
        session.info["actor"] = actor(int(user["id"]))
        with session.begin():
            task = session.get(AsyncTask, int(admitted["id"]))
            record = session.scalar(
                select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
            )
            now = utcnow()
            record.status, record.finished_at, record.adapter = "succeeded", now, "kling_video.v1"
            manifest = []
            for index in (3, 1):
                media_id, asset_id = next_id(), next_id()
                session.add(
                    MediaFile(
                        id=media_id,
                        project_id=task.project_id,
                        scope_user_id=None,
                        created_by=task.initiated_by,
                        updated_by=task.initiated_by,
                        storage_locator=f"minio://fixture/private-video-{media_id}",
                        format_code="video/mp4",
                        byte_size=100 * index,
                        width=64,
                        height=32,
                        duration_ms=1000 * index,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
                session.add(
                    MediaAsset(
                        id=asset_id,
                        record_id=record.id,
                        output_index=index,
                        media_id=media_id,
                        media_type="video",
                        name=f"视频产物 {index}",
                        row_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                manifest.append(
                    {
                        "output_index": index,
                        "asset_id": str(asset_id),
                        "media_type": "video",
                        "saved": index == 3,
                    }
                )
                media[index - 1] = media_id
            task.status, task.next_action = "running", "save"
            record.response_data = {"expected_count": 3, "media_manifest": manifest}

    for status, indices in (("running", [2]), ("failed", [0, 2]), ("succeeded", [0, 2])):
        with identity_app[1]() as session:
            session.info["actor"] = actor(int(user["id"]))
            with session.begin():
                task = session.get(AsyncTask, int(admitted["id"]))
                record = session.scalar(
                    select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
                )
                task.status = status
                task.finished_at = utcnow() if status != "running" else None
                task.error = {"code": "download_failed"} if status == "failed" else None
                if status != "running":
                    response_data = deepcopy(record.response_data)
                    response_data["media_manifest"][1]["saved"] = True
                    record.response_data = response_data
        response = owner.get(f"{TASKS}/{admitted['id']}")
        assert response.status_code == 200, response.text
        current = response.json()
        body = json.loads(current["resultJson"])
        assert current["status"] == status and current["resultState"] == "READY"
        assert "video" not in body
        assert [item["outputIndex"] for item in body["videos"]] == indices
        assert [item["storageKey"] for item in body["videos"]] == [
            f"resource:{media[index]}" for index in indices
        ]
        assert current["outputs"] == [
            {
                "outputIndex": index,
                "mediaType": "video",
                "materializedAssetId": generated_asset_id(admitted["id"], index),
            }
            for index in indices
        ]
