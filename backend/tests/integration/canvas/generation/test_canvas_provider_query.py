"""原失败视频经真实 HTTP/供应商 GET parser/隔离 MySQL 与 MinIO 取回。"""

import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest
from sqlalchemy import func, select

import short_drama.api.v1.canvas.generation.providers.provider_tasks as canvas_provider_tasks
from short_drama.ai import GenerationError, GenerationGateway
from short_drama.core.crypto import KeyCipher
from short_drama.core.exceptions import StorageUnavailable
from short_drama.dao.generations.runtime.lifecycle import LeaseLost
from short_drama.domain import AIGenerationRecord, AsyncTask, CanvasResult, MediaAsset, MediaFile
from short_drama.service.base import utcnow
from short_drama.service.generations.results.archive import GenerationArchive
from short_drama.service.generations.runtime.lifecycle import finish
from tests.integration.canvas.generation.test_canvas_generation_media_runtime import (
    playable_fixture,
)
from tests.integration.canvas.generation.test_canvas_generation_runtime import (
    TASKS,
    admit,
    bind,
    records,
    seed,
)
from tests.integration.canvas.resources.test_canvas_resources import resource_app as resource_app
from tests.integration.standard.identity.test_identity_collaboration import account
from tests.integration.standard.identity.test_identity_collaboration import (
    identity_app as identity_app,
)
from tests.support.model_config import edit_http_model

pytestmark = pytest.mark.integration
FROZEN_KEY = "controlled-frozen-video-key"
FROZEN_HEADER = {"name": "X-Original-Video-Fixture", "value": "controlled-frozen-video-header"}
PROVIDER_ID = "original-video-task"


def update_key(client, identifier, key, *, headers=None):
    path = "/api/v1/ai-model-configs/" + identifier
    current = client.get(path)
    assert current.status_code == 200, current.text
    payload = {"row_version": current.json()["row_version"], "apikey": key}
    if headers is not None:
        payload["headers"] = headers
    updated = edit_http_model(client, path, json=payload)
    assert updated.status_code == 200, updated.text
    return updated.json()


def failed_video(app, name, *, anonymous=False, client=None, user=None, project=None):
    client, user, project, path, request = seed(
        app,
        name.replace("canvas_video_query_", "cvq_"),
        kind="video",
        client=client,
        user=user,
        project=project,
    )
    model = update_key(
        client,
        request["logicalModelId"],
        None if anonymous else FROZEN_KEY,
        headers=[] if anonymous else [FROZEN_HEADER],
    )
    assert model["has_api_key"] is (not anonymous)
    assert model["headers"] == (
        [] if anonymous else [{"name": FROZEN_HEADER["name"], "has_value": True}]
    )
    task = admit(client, request)
    with app[1].begin() as session:
        row = session.get(AsyncTask, int(task["id"]))
        call = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == row.id)
        )
        finish(row, "failed", {"code": "poll_failed", "message": "原查询失败"})
        call.provider_task_id = PROVIDER_ID
        call.status = "failed"
        call.finished_at = call.updated_at = utcnow()
        call.error = {"code": "poll_failed", "message": "原查询失败"}
    return client, user, project, path, request, task


def query_path(task):
    return f"{TASKS}/{task['id']}/query-provider"


def provider(
    app,
    monkeypatch,
    *,
    status="running",
    observation=None,
    anonymous=False,
    content=None,
    media_url="https://controlled-media.example.test/original.mp4",
):
    """控制网络边界，仍执行真实 poll GET、认证头与 Ark 返回体解析。"""
    gateway = GenerationGateway(app[2])
    calls = []

    def response(method, url, snapshot, headers, body, *, canvas_video, agnes_video):
        calls.append((method, url))
        assert method == "GET" and body is None
        assert canvas_video is False and agnes_video is False
        assert url == (
            "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks/" + PROVIDER_ID
        )
        assert snapshot["budget_seconds"] <= 60
        assert headers == (
            {}
            if anonymous
            else {
                "Authorization": "Bearer " + FROZEN_KEY,
                FROZEN_HEADER["name"]: FROZEN_HEADER["value"],
            }
        )
        if observation:
            observation()
        return {
            "id": PROVIDER_ID,
            "status": status,
            "content": {"video_url": media_url},
        }

    real_download = gateway.download_media_stream

    def download(url, limit, *, snapshot, credential, **kwargs):
        assert url == media_url
        assert content and limit >= len(content)
        assert snapshot["canvas_auth_version"] == 1
        assert credential.api_key.get_secret_value() == ("" if anonymous else FROZEN_KEY)
        assert [
            {"name": item.name, "value": item.value.get_secret_value()}
            for item in credential.headers
        ] == ([] if anonymous else [FROZEN_HEADER])
        return real_download(url, limit, snapshot=snapshot, credential=credential, **kwargs)

    monkeypatch.setattr(gateway, "_json_request", response)
    if content is not None:
        monkeypatch.setattr(gateway, "download_media_stream", download)
    monkeypatch.setattr(canvas_provider_tasks, "GenerationGateway", lambda _settings: gateway)
    return calls


@pytest.fixture
def video_download_source(tmp_path):
    content = playable_fixture(tmp_path, "video")
    requests = []

    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            requested = self.headers.get("Range")
            requests.append((requested, self.headers.get("Authorization")))
            match = re.fullmatch(r"bytes=(\d+)-(\d+)", requested or "")
            if match:
                start, requested_end = map(int, match.groups())
                end = min(requested_end, len(content) - 1)
                data = content[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(content)}")
                self.send_header("ETag", '"provider-video-v1"')
            else:
                data = content
                self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Source)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/original.mp4", content, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
        assert not thread.is_alive()


@pytest.mark.parametrize("status", ["running", "failed"])
def test_original_video_query_preserves_failure_and_never_creates_generation(
    identity_app, monkeypatch, status
):
    client, user, _, path, request, task = failed_video(
        identity_app, "canvas_video_query_" + status
    )
    before = client.get(path + "/my-document").json()
    update_key(
        client,
        request["logicalModelId"],
        "rotated-new-video-key",
        headers=[{"name": FROZEN_HEADER["name"], "value": "rotated-new-video-header"}],
    )
    calls = provider(identity_app, monkeypatch, status=status)
    response = client.post(query_path(task))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["recovered"] is False and result["task"]["status"] == "failed"
    assert result["providerStatus"] == ("processing" if status == "running" else "failed")
    assert result["task"]["id"] == task["id"]
    assert result["task"]["outputs"] == []
    assert FROZEN_KEY not in response.text and "rotated-new-video-key" not in response.text
    assert FROZEN_HEADER["value"] not in response.text
    assert "rotated-new-video-header" not in response.text
    assert len(calls) == 1
    assert records(identity_app, user) == {"tasks": 1, "records": 1, "bindings": 1}
    assert client.get(path + "/my-document").json() == before
    with identity_app[1]() as session:
        row = session.get(AsyncTask, int(task["id"]))
        assert row.lock_token is None and row.locked_until is None
        assert row.next_action is None and row.message_status == "idle"


def test_originally_anonymous_frozen_provider_remains_anonymous(identity_app, monkeypatch):
    client, user, _, path, request, task = failed_video(
        identity_app, "canvas_video_query_anonymous", anonymous=True
    )
    before = client.get(path + "/my-document").json()
    update_key(client, request["logicalModelId"], FROZEN_KEY, headers=[FROZEN_HEADER])
    calls = provider(identity_app, monkeypatch, anonymous=True)
    response = client.post(query_path(task))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["recovered"] is False and result["task"]["status"] == "failed"
    assert result["task"]["id"] == task["id"] and result["task"]["outputs"] == []
    assert FROZEN_KEY not in response.text and FROZEN_HEADER["value"] not in response.text
    assert len(calls) == 1
    assert records(identity_app, user) == {"tasks": 1, "records": 1, "bindings": 1}
    assert client.get(path + "/my-document").json() == before


@pytest.mark.parametrize("missing", ["unknown", "credentials", "unsafe-id", "unsupported"])
def test_unconfirmed_or_unavailable_original_provider_is_rejected_without_get(
    identity_app, monkeypatch, missing
):
    client, _, _, _, _, task = failed_video(identity_app, "canvas_video_query_missing_" + missing)
    with identity_app[1].begin() as session:
        call = session.scalar(select(AIGenerationRecord))
        if missing == "unknown":
            call.status, call.provider_task_id = "unknown", None
        elif missing == "credentials":
            call.credential_cipher = None
        elif missing == "unsafe-id":
            call.provider_task_id = "../other-task?key=private"
        else:
            call.adapter = "openai_responses.v1"
    calls = provider(identity_app, monkeypatch)
    response = client.post(query_path(task))
    assert response.status_code == 409, response.text
    assert calls == []
    assert client.get(f"{TASKS}/{task['id']}").json()["status"] == "failed"


def test_nonfailed_and_other_authors_cannot_query_original_video(identity_app, monkeypatch):
    client, _, project, _, _, task = failed_video(identity_app, "canvas_video_query_author")
    member, other = account(identity_app, "canvas_video_query_reader")
    member.headers["X-Canvas-Actor"] = other["id"]
    calls = provider(identity_app, monkeypatch)
    assert member.post(query_path(task)).status_code == 404
    with identity_app[1].begin() as session:
        row = session.get(AsyncTask, int(task["id"]))
        row.status, row.finished_at = "running", None
    assert client.post(query_path(task)).status_code == 409
    assert calls == []


def test_nonvideo_query_does_not_call_provider(identity_app, monkeypatch):
    client, _, _, _, request = seed(identity_app, "canvas_video_query_wrong_type")
    task = admit(client, request)
    with identity_app[1].begin() as session:
        finish(session.get(AsyncTask, int(task["id"])), "failed")
    calls = provider(identity_app, monkeypatch)
    assert client.post(query_path(task)).status_code == 409
    assert calls == []


def test_concurrent_original_query_owns_one_failed_lease_and_only_one_get(
    identity_app, monkeypatch
):
    client, _, _, _, _, task = failed_video(identity_app, "canvas_video_query_parallel")
    entered, release = Event(), Event()

    def observe():
        with identity_app[1]() as session:
            row = session.get(AsyncTask, int(task["id"]))
            assert row.status == "failed" and row.lock_token and row.next_action is None
        entered.set()
        assert release.wait(10)

    calls = provider(identity_app, monkeypatch, observation=observe)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, query_path(task))
        try:
            assert entered.wait(10)
            second = client.post(query_path(task))
            assert second.status_code == 409, second.text
            assert second.json()["error"]["code"] == "canvas_provider_query_busy"
        finally:
            release.set()
        result = first.result(timeout=15)
    assert result.status_code == 200, result.text
    assert len(calls) == 1


def test_changed_operation_lease_after_get_cannot_finish_original_task(identity_app, monkeypatch):
    client, _, _, _, _, task = failed_video(identity_app, "canvas_video_query_changed")

    def change():
        with identity_app[1].begin() as session:
            row = session.get(AsyncTask, int(task["id"]))
            row.message_version += 1
            row.lock_token = row.locked_until = None

    calls = provider(identity_app, monkeypatch, observation=change)
    response = client.post(query_path(task))
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "canvas_provider_query_changed"
    assert len(calls) == 1


def test_default_archive_cannot_save_a_terminal_task_without_special_ownership(identity_app):
    _, _, _, _, _, task = failed_video(identity_app, "canvas_video_query_default_archive")
    with identity_app[1]() as session:
        row = session.get(AsyncTask, int(task["id"]))
        call = session.scalar(select(AIGenerationRecord))
    archive = GenerationArchive(identity_app[1], identity_app[2], None, None)
    with pytest.raises(LeaseLost):
        archive.save_one(row, call, {"output_index": 1}, row.message_version, "not-a-query-lease")
    with identity_app[1]() as session:
        assert session.scalar(select(func.count()).select_from(MediaFile)) == 0


def test_expired_manifest_refreshes_original_provider_without_changing_output_identity(
    identity_app, monkeypatch
):
    client, user, _, _, _, task = failed_video(identity_app, "canvas_video_query_expired_url")
    key = identity_app[2].encryption_key
    cipher = KeyCipher(key.get_secret_value() if key else None)
    old_url = "https://controlled-media.example.test/expired.mp4"
    with identity_app[1].begin() as session:
        record = session.scalar(select(AIGenerationRecord))
        record.status = "succeeded"
        record.response_data = {
            "expected_count": 1,
            "media_manifest": [
                {
                    "output_index": 1,
                    "asset_id": "123456789",
                    "media_type": "video",
                    "source_cipher": cipher.encrypt(old_url),
                    "transfer": {"uploaded_bytes": 8},
                    "save_error": {"code": "download_failed"},
                }
            ],
        }
    calls = provider(identity_app, monkeypatch, status="succeeded")
    observed_urls = []

    def save(_archive, _task, _record, entry, *_args, **_kwargs):
        url = cipher.decrypt(entry["source_cipher"])
        observed_urls.append(url)
        if url == old_url:
            raise GenerationError("download_failed", http_status=403)
        raise StorageUnavailable("stop after refreshed URL is persisted")

    monkeypatch.setattr(GenerationArchive, "save_one", save)
    response = client.post(query_path(task))
    assert response.status_code == 503
    assert old_url not in response.text and FROZEN_KEY not in response.text
    assert observed_urls == [old_url, "https://controlled-media.example.test/original.mp4"]
    assert len(calls) == 1 and calls[0][0] == "GET"
    assert records(identity_app, user) == {"tasks": 1, "records": 1, "bindings": 1}
    with identity_app[1]() as session:
        row = session.get(AsyncTask, int(task["id"]))
        record = session.scalar(select(AIGenerationRecord))
        entry = record.response_data["media_manifest"][0]
        assert row.status == "failed" and row.lock_token is None
        assert entry["output_index"] == 1 and entry["asset_id"] == "123456789"
        assert cipher.decrypt(entry["source_cipher"]) == observed_urls[1]
        assert entry["transfer"] == {"uploaded_bytes": 8}
        assert "save_error" not in entry


@pytest.mark.skipif(
    os.environ.get("RUN_CANVAS_RESOURCE_MINIO") != "1",
    reason="Enable actual isolated original-provider video MinIO verification",
)
@pytest.mark.parametrize("save_failure", [None, "lost-ack", "unavailable"])
def test_original_video_manifest_is_reused_after_save_failure_then_private_bind(
    resource_app, monkeypatch, video_download_source, save_failure
):
    app, factory, settings = resource_app
    settings = settings.model_copy(update={"generation_allowed_hosts": ["127.0.0.1"]})
    app.state.settings = settings
    resource_app = app, factory, settings
    client, user, project, path, request, task = failed_video(
        resource_app, "canvas_video_query_save_" + str(save_failure)
    )
    member, other = account(resource_app, "canvas_video_query_share")
    member.headers["X-Canvas-Actor"] = other["id"]
    before = client.get(path + "/my-document").json()
    media_url, content, downloads = video_download_source
    calls = provider(
        resource_app, monkeypatch, status="succeeded", content=content, media_url=media_url
    )
    storage = resource_app[0].state.storage
    original_put = storage.put
    puts = 0

    def put(*args, **kwargs):
        nonlocal puts
        puts += 1
        if save_failure == "unavailable" and puts == 1:
            raise StorageUnavailable("controlled outage before object write")
        result = original_put(*args, **kwargs)
        if save_failure == "lost-ack" and puts == 1:
            raise StorageUnavailable("controlled lost ACK after real object write")
        return result

    monkeypatch.setattr(storage, "put", put)
    response = client.post(query_path(task))
    if save_failure:
        assert response.status_code == 503, response.text
        with resource_app[1]() as session:
            call = session.scalar(select(AIGenerationRecord))
            manifest = call.response_data["media_manifest"]
            asset_identity = manifest[0]["asset_id"]
            assert not manifest[0].get("saved")
            row = session.get(AsyncTask, int(task["id"]))
            assert row.status == "failed" and row.lock_token is None
            assert session.scalar(select(func.count()).select_from(CanvasResult)) == 0
        response = client.post(query_path(task))
    else:
        asset_identity = None
    assert response.status_code == 200, response.text
    result = response.json()
    current = result["task"]
    assert result["recovered"] is True and result["providerStatus"] == "succeeded"
    assert current["status"] == "succeeded" and current["resultState"] == "READY"
    assert current["id"] == task["id"] and len(calls) == 1
    assert records(resource_app, user) == {"tasks": 1, "records": 1, "bindings": 1}
    media = json.loads(current["resultJson"])["videos"][0]
    assert (media["width"], media["height"], media["durationMs"]) == (160, 90, 1000)
    assert media["bytes"] == len(content) and media["mimeType"] == "video/mp4"
    assert client.get(media["url"]).content == content
    assert member.get(media["url"]).status_code == 404
    assert client.get(path + "/my-document").json() == before
    with resource_app[1]() as session:
        archived = session.scalar(select(MediaFile))
        assert archived.checksum_sha256 == hashlib.sha256(content).hexdigest()
        assert archived.storage_locator.startswith("minio://canvas-test-")
        asset = session.scalar(select(MediaAsset))
        assert asset_identity is None or str(asset.id) == asset_identity
        assert session.scalar(select(CanvasResult)).attachment_status == "detached"
    repeated = client.post(query_path(task))
    assert repeated.status_code == 200 and repeated.json() == result
    assert len(calls) == 1 and puts == (2 if save_failure else 1)
    assert downloads == [("bytes=0-8388607", None)] * (2 if save_failure else 1)
    bound = bind(client, request, current)
    assert bound["result"]["node"]["metadata"]["storageKey"] == media["storageKey"]
    assert member.get(media["url"]).status_code == 404
    assert client.get(media["url"]).content == content
    assert member.post(query_path(task)).status_code == 404
