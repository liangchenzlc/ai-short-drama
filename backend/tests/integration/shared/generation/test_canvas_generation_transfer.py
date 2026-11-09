"""Real MySQL and MinIO with a local, controllable generated-media source."""

import base64
import gzip
import os
import random
import re
import socket
import subprocess
import sys
import threading
import time
import zlib
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from short_drama.ai import GenerationError, GenerationGateway
from short_drama.core.config import Settings
from short_drama.domain import AIGenerationRecord, AsyncTask, MediaAsset, MediaFile
from short_drama.service.base import utcnow
from short_drama.service.generations.results.archive import GenerationArchive
from short_drama.service.generations.runtime.lifecycle import TaskRuntimeService
from short_drama.storage.minio import MinioStorage
from short_drama.tasks.runtime.recovery import recover
from tests.integration.shared.generation.test_generation_execution import seeded
from tests.support.integration.identity import session_factory

pytestmark = pytest.mark.integration


@pytest.fixture
def transfer_storage():
    endpoint = os.environ.get("TEST_MINIO_ENDPOINT")
    if not endpoint:
        pytest.skip("TEST_MINIO_ENDPOINT is required for isolated MinIO tests")
    suffix = uuid4().hex[:12]
    settings = Settings(
        _env_file=None,
        encryption_key=base64.b64encode(b"x" * 32).decode(),
        model_discovery_allowed_hosts=["127.0.0.1"],
        minio_endpoint=endpoint,
        minio_access_key=os.environ["TEST_MINIO_ACCESS_KEY"],
        minio_secret_key=os.environ["TEST_MINIO_SECRET_KEY"],
        minio_secure=False,
        minio_image_bucket=f"transfer-image-{suffix}",
        minio_video_bucket=f"transfer-video-{suffix}",
        minio_audio_bucket=f"transfer-audio-{suffix}",
    )
    storage = MinioStorage(settings)
    buckets = [
        settings.minio_image_bucket,
        settings.minio_video_bucket,
        settings.minio_audio_bucket,
    ]
    for bucket in buckets:
        storage.client.make_bucket(bucket)
    try:
        yield settings, storage
    finally:
        for bucket in buckets:
            for item in storage.iter_objects(bucket, ""):
                storage.remove(item.bucket, item.object_name)
            storage.client.remove_bucket(bucket)
        storage.close()


@pytest.fixture
def media_source():
    data = random.Random(1).randbytes(1700 * 1700 * 3)
    image = Image.frombytes("RGB", (1700, 1700), data)
    output = BytesIO()
    image.save(output, format="PNG", compress_level=0)
    content = output.getvalue()
    assert len(content) > 8 * 1024**2
    state = {
        "calls": [],
        "fail_offset": 8 * 1024**2,
        "etag": '"original"',
        "mode": None,
        "hold_offset": None,
        "held": threading.Event(),
        "release": threading.Event(),
        "posts": [],
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            value = self.headers.get("Range")
            state["calls"].append((value, self.headers.get("If-Range")))
            if state["mode"] in {"403", "404", "410"}:
                self.send_response(int(state["mode"]))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state["mode"] == "empty":
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                return
            match = re.fullmatch(r"bytes=(\d+)-(\d+)", value or "")
            start, end = (
                (int(match[1]), min(int(match[2]), len(content) - 1))
                if match
                else (0, len(content) - 1)
            )
            if start and state["mode"] == "416":
                self.send_response(416)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if start and state["mode"] == "200":
                match = None
                start, end = 0, len(content) - 1
            body = content[start : end + 1]
            if state["mode"] in {"gzip", "deflate"}:
                match = None
                body = (
                    gzip.compress(content, compresslevel=1)
                    if state["mode"] == "gzip"
                    else zlib.compress(content, level=1)
                )
            self.send_response(206 if match else 200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "image/png")
            if state["mode"] in {"gzip", "deflate"}:
                self.send_header("Content-Encoding", state["mode"])
            if state["mode"] != "no_etag":
                self.send_header("ETag", state["etag"])
            if match:
                first = start - 1 if start and state["mode"] == "bad_range" else start
                self.send_header("Content-Range", f"bytes {first}-{end}/{len(content)}")
            self.end_headers()
            if state["hold_offset"] == start:
                state["held"].set()
                state["release"].wait(60)
            if state["fail_offset"] == start:
                state["fail_offset"] = None
                self.wfile.write(body[:1024])
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            state["posts"].append(self.path)
            self.send_error(500)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/image?signature=private", content, state
    finally:
        state["release"].set()
        server.shutdown()
        server.server_close()
        worker.join()


@pytest.fixture
def changing_redirect_source():
    images = []
    for seed in (31, 32):
        raw = random.Random(seed).randbytes(1700 * 1700 * 3)
        output = BytesIO()
        Image.frombytes("RGB", (1700, 1700), raw).save(output, format="PNG", compress_level=0)
        images.append(output.getvalue())
    assert len(images[0]) == len(images[1]) > 8 * 1024**2
    state = {"calls": [], "switched": False, "interrupt": False, "posts": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            value = self.headers.get("Range")
            state["calls"].append((self.path, value, self.headers.get("If-Range")))
            if self.path.startswith("/source"):
                target = (
                    "/second?target-signature=private-b"
                    if state["switched"]
                    else "/first?target-signature=private-a"
                )
                self.send_response(302)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            first = self.path.startswith("/first")
            content = images[0 if first else 1]
            match = re.fullmatch(r"bytes=(\d+)-(\d+)", value or "")
            start, end = (
                (int(match[1]), min(int(match[2]), len(content) - 1))
                if match
                else (0, len(content) - 1)
            )
            body = content[start : end + 1]
            self.send_response(206 if match else 200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("ETag", '"shared-validator"')
            if match:
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(content)}")
            self.end_headers()
            try:
                if state["interrupt"] and start:
                    state["interrupt"] = False
                    state["switched"] = True
                    self.wfile.write(body[:1024])
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                self.wfile.write(body)
                if first and not state["interrupt"]:
                    state["switched"] = True
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_POST(self):
            state["posts"].append(self.path)
            self.send_error(500)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield (
            f"http://127.0.0.1:{server.server_port}/source?signature=private-origin",
            images,
            state,
        )
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


@pytest.mark.parametrize("restart", [False, True])
def test_redirect_target_change_never_combines_different_resources_with_matching_etags(
    mysql_engine, db_session, transfer_storage, changing_redirect_source, restart
):
    settings, storage = transfer_storage
    url, images, source = changing_redirect_source
    source["interrupt"] = restart
    factory, archive, store, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    if restart:
        with pytest.raises(GenerationError):
            archive.save_one(task, record, entry, 1, token)
        with factory.begin() as session:
            manifest = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
            first = url.split("/source", 1)[0] + "/first?target-signature=private-a"
            assert manifest["transfer"]["target_hash"] == sha256(first.encode()).hexdigest()
            task = session.get(AsyncTask, task.id)
            task.locked_until = utcnow() - timedelta(seconds=1)
        assert recover(factory, settings) == 1
        task, record, token = store.claim_execution(task.id, 2)
        entry = record.response_data["media_manifest"][0]
        version = 2
    else:
        version = 1
    assert archive.save_one(task, record, entry, version, token)
    with factory() as session:
        current = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        media = session.get(MediaFile, asset.media_id)
        key = media.storage_locator.split("/", 3)[3]
        with storage.open(settings.minio_image_bucket, key) as stream:
            assert b"".join(stream.stream(65536)) == images[1]
        assert asset.id == int(entry["asset_id"]) and asset.output_index == 2
        assert "private-origin" not in str(current) and "private-b" not in str(current)
        second = url.split("/source", 1)[0] + "/second?target-signature=private-b"
        assert current["transfer"]["target_hash"] == sha256(second.encode()).hexdigest()
    ranges = [item[1] for item in source["calls"] if item[0].startswith("/source")]
    assert ranges == (
        ["bytes=0-8388607", "bytes=8388608-16777215", "bytes=8388608-16777215", None]
        if restart
        else ["bytes=0-8388607", "bytes=8388608-16777215", None]
    )
    assert source["posts"] == []


def start_transfer(
    mysql_engine, settings, storage, url, *, kind="image", adapter="fixture", claim=True
):
    factory = session_factory(mysql_engine)
    task_id, record_id = seeded(factory, kind)
    archive = GenerationArchive(factory, settings, GenerationGateway(settings), storage)
    with factory.begin() as session:
        task = session.get(AsyncTask, task_id)
        record = session.get(AIGenerationRecord, record_id)
        record.request_data = {"source": {"scene": "canvas_node"}, "canvas_request": {}}
        record.status = "succeeded"
        record.adapter = adapter
        entry = archive.prepare(task, record, [{"url": url, "output_index": 2}])[0]
        record.response_data = {
            "media_manifest": [entry],
            "expected_count": 2,
            "archive_started_at": utcnow().isoformat(),
        }
        task.next_action = "save"
    store = TaskRuntimeService(factory, settings)
    if claim:
        task, record, token = store.claim_execution(task_id, 1)
    else:
        token = None
    return factory, archive, store, task, record, token, entry


def test_interrupted_canvas_download_resumes_after_worker_lease_recovery(
    mysql_engine, db_session, transfer_storage, media_source
):
    settings, storage = transfer_storage
    url, expected, source = media_source
    factory, archive, store, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    task_id, record_id = task.id, record.id
    with pytest.raises(GenerationError):
        archive.save_one(task, record, entry, 1, token)

    with factory.begin() as session:
        task = session.get(AsyncTask, task_id)
        current = session.get(AIGenerationRecord, record_id).response_data["media_manifest"][0]
        assert current["transfer"]["uploaded_bytes"] == 8 * 1024**2
        assert current["transfer"]["downloaded_bytes"] >= current["transfer"]["uploaded_bytes"]
        assert "signature=private" not in str(current)
        task.locked_until = utcnow() - timedelta(seconds=1)

    assert recover(factory, settings) == 1
    task, record, token = store.claim_execution(task_id, 2)
    entry = record.response_data["media_manifest"][0]
    assert archive.save_one(task, record, entry, 2, token)
    assert source["calls"][-1][0] == "bytes=8388608-16777215"
    assert source["calls"][-1][1] == '"original"'
    with factory() as session:
        record = session.get(AIGenerationRecord, record_id)
        saved = record.response_data["media_manifest"][0]
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record_id))
        media = session.get(MediaFile, asset.media_id)
        assert asset.id == int(entry["asset_id"]) and asset.output_index == 2
        assert saved["saved"] and saved["transfer"]["phase"] == "complete"
        assert media.byte_size == len(expected)
        with storage.open(
            settings.minio_image_bucket, media.storage_locator.split("/", 3)[3]
        ) as stream:
            assert b"".join(stream.stream(65536)) == expected


@pytest.mark.parametrize("mode", ["changed_etag", "bad_range", "200", "416", "updated_url"])
def test_invalid_resume_restarts_at_zero_without_creating_a_new_asset(
    mysql_engine, db_session, transfer_storage, media_source, mode
):
    settings, storage = transfer_storage
    url, expected, source = media_source
    factory, archive, store, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    with pytest.raises(GenerationError):
        archive.save_one(task, record, entry, 1, token)
    if mode == "changed_etag":
        source["etag"] = '"changed"'
    elif mode == "updated_url":
        new_cipher = archive._cipher().encrypt(url + "-renewed")
        with factory.begin() as session:
            current = session.get(AIGenerationRecord, record.id)
            response = deepcopy(current.response_data)
            response["media_manifest"][0]["source_cipher"] = new_cipher
            current.response_data = response
    else:
        source["mode"] = mode
    with factory() as session:
        entry = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
    start = len(source["calls"])
    assert archive.save_one(task, record, entry, 1, token)
    calls = source["calls"][start:]
    if mode == "updated_url":
        assert calls[0][0] == "bytes=0-8388607"
    else:
        assert calls[0][0] == "bytes=8388608-16777215"
        assert calls[1][0] is None
    with factory() as session:
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        assert asset.id == int(entry["asset_id"]) and asset.output_index == 2
        assert session.get(MediaFile, asset.media_id).byte_size == len(expected)


def test_expired_worker_cannot_register_a_part_after_minio_put(
    mysql_engine, db_session, transfer_storage, media_source, monkeypatch
):
    from short_drama.dao.generations.runtime.lifecycle import LeaseLost

    settings, storage = transfer_storage
    url, _, source = media_source
    source["fail_offset"] = None
    factory, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    real_put = storage.put

    def revoke_lease(*args, **kwargs):
        result = real_put(*args, **kwargs)
        with factory.begin() as session:
            session.get(AsyncTask, task.id).lock_token = "replacement-worker"
        return result

    monkeypatch.setattr(storage, "put", revoke_lease)
    with pytest.raises(LeaseLost):
        archive.save_one(task, record, entry, 1, token)
    with factory() as session:
        current = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
        assert current["transfer"]["uploaded_bytes"] == 0
        assert not current.get("saved")
        assert session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id)) is None
    assert (
        len(list(storage.iter_objects(settings.minio_image_bucket, "generations/transfers/"))) == 1
    )


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_missing_or_damaged_checkpoint_is_discarded_before_resume(
    mysql_engine, db_session, transfer_storage, media_source, damage
):
    settings, storage = transfer_storage
    url, expected, source = media_source
    factory, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    with pytest.raises(GenerationError):
        archive.save_one(task, record, entry, 1, token)
    with factory() as session:
        entry = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
    key = entry["transfer"]["parts"][0]["key"]
    if damage == "missing":
        storage.remove(settings.minio_image_bucket, key)
    else:
        storage.put(
            settings.minio_image_bucket, key, BytesIO(b"bad"), 3, "application/octet-stream"
        )
    start = len(source["calls"])
    assert archive.save_one(task, record, entry, 1, token)
    assert source["calls"][start][0] == "bytes=0-8388607"
    with factory() as session:
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        assert session.get(MediaFile, asset.media_id).byte_size == len(expected)


def test_lost_checkpoint_ack_uses_committed_part_without_reuploading(
    mysql_engine, db_session, transfer_storage, media_source, monkeypatch
):
    from short_drama.service.generations.results.transfer import CanvasTransfer

    settings, storage = transfer_storage
    url, expected, source = media_source
    source["fail_offset"] = None
    factory, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    real_checkpoint = CanvasTransfer.checkpoint
    lost = False

    def lose_ack(transfer):
        nonlocal lost
        real_checkpoint(transfer)
        if transfer.state["uploaded_bytes"] == 8 * 1024**2 and not lost:
            lost = True
            raise RuntimeError("checkpoint commit acknowledged too late")

    monkeypatch.setattr(CanvasTransfer, "checkpoint", lose_ack)
    with pytest.raises(RuntimeError, match="acknowledged"):
        archive.save_one(task, record, entry, 1, token)
    with factory() as session:
        entry = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
        assert entry["transfer"]["uploaded_bytes"] == 8 * 1024**2
    assert archive.save_one(task, record, entry, 1, token)
    assert [call[0] for call in source["calls"]] == [
        "bytes=0-8388607",
        "bytes=8388608-16777215",
    ]
    with factory() as session:
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        assert session.get(MediaFile, asset.media_id).byte_size == len(expected)


def test_cancelled_task_blocks_late_registration_and_expired_parts_are_cleaned(
    mysql_engine, db_session, transfer_storage, media_source
):
    from short_drama.dao.generations.runtime.lifecycle import LeaseLost
    from short_drama.service.generations.results.transfer_cleanup import cleanup_canvas_transfers
    from short_drama.service.generations.runtime.lifecycle import finish

    settings, storage = transfer_storage
    url, _, source = media_source
    factory, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    with pytest.raises(GenerationError):
        archive.save_one(task, record, entry, 1, token)
    with factory.begin() as session:
        current = session.get(AsyncTask, task.id)
        finish(current, "cancelled")
        entry = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
    calls = len(source["calls"])
    with pytest.raises(LeaseLost):
        archive.save_one(task, record, entry, 1, token)
    assert len(source["calls"]) == calls
    result = cleanup_canvas_transfers(
        factory, storage, settings, now=utcnow() + timedelta(days=8), apply=True
    )
    assert result["removed"] == 1
    with factory() as session:
        current = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
        assert "transfer" not in current and not current.get("saved")


def test_unvalidated_source_downloads_from_zero_without_range_resume(
    mysql_engine, db_session, transfer_storage, media_source
):
    settings, storage = transfer_storage
    url, expected, source = media_source
    source.update(mode="no_etag", fail_offset=None)
    factory, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    assert archive.save_one(task, record, entry, 1, token)
    assert [call[0] for call in source["calls"]] == ["bytes=0-8388607", None]
    with factory() as session:
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        assert session.get(MediaFile, asset.media_id).byte_size == len(expected)


def test_ordinary_canvas_empty_output_remains_a_download_failure(
    mysql_engine, db_session, transfer_storage, media_source
):
    settings, storage = transfer_storage
    url, _, source = media_source
    source["mode"] = "empty"
    factory, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    with pytest.raises(GenerationError, match="download_failed"):
        archive.save_one(task, record, entry, 1, token)
    with factory() as session:
        assert session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id)) is None


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_compressed_source_is_retrieved_only_by_full_decoded_get(
    mysql_engine, db_session, transfer_storage, media_source, monkeypatch, encoding
):
    settings, storage = transfer_storage
    url, expected, source = media_source
    source.update(mode=encoding, fail_offset=None)
    factory, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url
    )
    observed = []
    real_put = storage.put

    def observe_progress(*args, **kwargs):
        with factory() as session:
            current = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
            observed.append(current["transfer"])
        return real_put(*args, **kwargs)

    monkeypatch.setattr(storage, "put", observe_progress)
    assert archive.save_one(task, record, entry, 1, token)
    assert [call[0] for call in source["calls"]] == ["bytes=0-8388607", None]
    assert observed[0]["total_bytes"] is None
    assert observed[0]["downloaded_bytes"] >= 8 * 1024**2
    assert observed[0]["uploaded_bytes"] == 0
    with factory() as session:
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        media = session.get(MediaFile, asset.media_id)
        assert media.byte_size == len(expected)
        key = media.storage_locator.split("/", 3)[3]
        with storage.open(settings.minio_image_bucket, key) as stream:
            assert b"".join(stream.stream(65536)) == expected


def test_eight_megabyte_chunk_is_one_put_not_a_hidden_multipart_upload(
    mysql_engine, db_session, transfer_storage, media_source, monkeypatch
):
    settings, storage = transfer_storage
    url, _, source = media_source
    source["fail_offset"] = None
    _, archive, _, task, record, token, entry = start_transfer(mysql_engine, settings, storage, url)
    create = storage.client._create_multipart_upload

    def refuse_part_multipart(bucket, key, *args, **kwargs):
        assert not key.endswith("/part"), "each checkpoint part must use a single PUT"
        return create(bucket, key, *args, **kwargs)

    monkeypatch.setattr(storage.client, "_create_multipart_upload", refuse_part_multipart)
    assert archive.save_one(task, record, entry, 1, token)


@pytest.mark.parametrize("adapter", ["ark_video.v1", "dashscope_video.v1", "modelhub_video.v1"])
@pytest.mark.parametrize("status", [403, 404, 410])
def test_canvas_video_stream_preserves_http_status_for_expired_link_recovery(
    mysql_engine, db_session, transfer_storage, media_source, adapter, status
):
    from short_drama.service.canvas.generation.video.video_policy import CanvasVideoDownloadError

    settings, storage = transfer_storage
    url, _, source = media_source
    source["mode"] = str(status)
    _, archive, _, task, record, token, entry = start_transfer(
        mysql_engine, settings, storage, url, kind="video", adapter=adapter
    )
    with pytest.raises(CanvasVideoDownloadError) as error:
        archive.save_one(task, record, entry, 1, token)
    assert error.value.http_status == status
    assert len(source["calls"]) == 1


def test_cleanup_removes_only_expired_orphans_and_scoped_incomplete_multipart(
    mysql_engine, db_session, transfer_storage, media_source
):
    assert find_spec("short_drama.service.generations.results.transfer_cleanup") is not None
    from short_drama.service.generations.results.transfer_cleanup import cleanup_canvas_transfers

    settings, storage = transfer_storage
    url, _, _ = media_source
    factory, _, _, task, record, _, entry = start_transfer(mysql_engine, settings, storage, url)
    bucket = settings.minio_image_bucket
    active = f"generations/transfers/{task.id}/{record.id}/{entry['asset_id']}/{'a' * 32}/part"
    orphan = f"generations/transfers/1/2/3/{'b' * 32}/part"
    multipart = f"generations/transfers/1/2/3/{'c' * 32}/assembled"
    foreign = "generations/unrelated/important"
    for key in (active, orphan, foreign):
        storage.put(bucket, key, BytesIO(b"test"), 4, "application/octet-stream")
    pending = storage.client._create_multipart_upload(bucket, multipart, {})
    outside = storage.client._create_multipart_upload(bucket, "unrelated/multipart", {})
    try:
        result = cleanup_canvas_transfers(
            factory, storage, settings, now=utcnow() + timedelta(days=2), apply=True
        )
        assert result["removed"] == 1 and result["aborted"] == 1
        remaining = {item.object_name for item in storage.iter_objects(bucket, "")}
        assert active in remaining and foreign in remaining and orphan not in remaining
        uploads = storage.client._list_multipart_uploads(bucket).uploads
        assert all(item.upload_id != pending for item in uploads)
        assert any(item.upload_id == outside for item in uploads)
    finally:
        storage.client._abort_multipart_upload(bucket, "unrelated/multipart", outside)


def test_multipart_listing_never_treats_another_buckets_upload_as_owned(transfer_storage):
    settings, storage = transfer_storage
    bucket = settings.minio_image_bucket
    foreign_bucket = "transfer-foreign-" + uuid4().hex[:12]
    storage.client.make_bucket(foreign_bucket)
    key = f"generations/transfers/1/2/3/{uuid4().hex}/assembled"
    owned = storage.client._create_multipart_upload(bucket, key, {})
    foreign = storage.client._create_multipart_upload(foreign_bucket, key, {})
    try:
        uploads = list(storage.iter_incomplete_uploads(bucket, "generations/transfers/"))
        assert any(item.upload_id == owned for item in uploads)
        assert all(item.upload_id != foreign for item in uploads)
    finally:
        storage.client._abort_multipart_upload(bucket, key, owned)
        storage.client._abort_multipart_upload(foreign_bucket, key, foreign)
        storage.client.remove_bucket(foreign_bucket)


def test_cleanup_removes_only_expired_terminal_verification_files(
    mysql_engine, db_session, transfer_storage, media_source, monkeypatch
):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from short_drama.service.generations.results import transfer_cleanup
    from short_drama.service.generations.runtime.lifecycle import finish

    settings, storage = transfer_storage
    url, _, _ = media_source
    factory, _, _, task, record, _, entry = start_transfer(mysql_engine, settings, storage, url)
    failed_task_id, failed_record_id = seeded(factory, "image")
    with factory.begin() as session:
        failed_task = session.get(AsyncTask, failed_task_id)
        finish(failed_task, "failed")
        failed_task.lock_token = "provider-query"
        failed_task.locked_until = utcnow() + timedelta(minutes=5)
    with TemporaryDirectory() as directory:
        root = Path(directory) / "canvas-only"
        root.mkdir()
        monkeypatch.setattr(transfer_cleanup, "transfer_temp_root", lambda: root)
        active = root / f"{task.id}-{record.id}-{entry['asset_id']}-abcdefgh"
        orphan = root / "1-2-3-bcdefghi"
        leased = root / f"{failed_task_id}-{failed_record_id}-3-defghijk"
        foreign = root / "other-tool"
        unknown_contents = root / "4-5-6-cdefghij"
        for path in (active, orphan, leased, foreign, unknown_contents):
            path.mkdir()
            (path / "media").write_bytes(b"test")
            old = time.time() - 2 * 86400
            os.utime(path, (old, old))
        (unknown_contents / "unrelated").write_bytes(b"keep")
        os.utime(unknown_contents, (old, old))
        result = transfer_cleanup.cleanup_canvas_transfers(factory, storage, settings, apply=True)
        assert result["removed_local"] == 1
        assert not orphan.exists()
        assert (
            active.exists() and leased.exists() and foreign.exists() and unknown_contents.exists()
        )


def test_celery_worker_hard_kill_resumes_confirmed_part_without_resubmission(
    mysql_engine, db_session, transfer_storage, media_source
):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from kombu import Queue
    from pydantic import SecretStr

    from short_drama.tasks.celery_app import make_celery, topology
    from short_drama.tasks.runtime.publisher import Publisher
    from tests.integration.canvas.generation.test_canvas_generation_broker import worker_environment

    rabbit_port = os.environ.get("TEST_RABBIT_PORT")
    if not rabbit_port:
        pytest.skip("TEST_RABBIT_PORT is required for the isolated Celery test")
    settings, storage = transfer_storage
    settings = settings.model_copy(
        update={
            "rabbitmq_host": "127.0.0.1",
            "rabbitmq_port": int(rabbit_port),
            "rabbitmq_user": os.environ["TEST_RABBIT_USER"],
            "rabbitmq_password": SecretStr(os.environ["TEST_RABBIT_PASSWORD"]),
            "generation_queue_namespace": "canvas_transfer_test_" + uuid4().hex,
        }
    )
    url, expected, source = media_source
    source.update(fail_offset=None, hold_offset=8 * 1024**2)
    factory, _, _, task, record, _, entry = start_transfer(
        mysql_engine, settings, storage, url, claim=False
    )
    with factory.begin() as session:
        current = session.get(AIGenerationRecord, record.id)
        response = deepcopy(current.response_data)
        response["expected_count"] = 1
        current.response_data = response
    celery = make_celery(settings)
    exchange, dead_exchange, queues = topology(settings)
    queue = queues["image"]
    processes = []
    temporary = TemporaryDirectory(prefix="test-canvas-celery-")

    def worker():
        environment = worker_environment(settings, factory)
        environment["TEMP"] = environment["TMP"] = temporary.name
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "celery",
                "-A",
                "short_drama.tasks.celery_app:app",
                "worker",
                "--pool=threads",
                "--concurrency=1",
                "--queues=" + queue.name,
                "--hostname=" + uuid4().hex + "@%h",
                "--without-gossip",
                "--without-mingle",
                "--without-heartbeat",
                "--loglevel=CRITICAL",
            ],
            cwd=Path(__file__).resolve().parents[4],
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        processes.append(process)
        return process

    try:
        first = worker()
        assert Publisher(factory, settings).tick()
        deadline = time.monotonic() + 45
        while not source["held"].wait(0.1) and time.monotonic() < deadline:
            assert first.poll() is None, "isolated Celery worker exited"
        assert source["held"].is_set(), "worker did not reach the second range"
        first.kill()
        first.wait(10)
        temporary_root = Path(temporary.name) / "short-drama-canvas-transfers"
        first_attempts = list(temporary_root.glob(f"{task.id}-{record.id}-{entry['asset_id']}-*"))
        assert len(first_attempts) == 1
        source["release"].set()
        source["hold_offset"] = None
        with factory.begin() as session:
            current = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
            assert current["transfer"]["uploaded_bytes"] == 8 * 1024**2
            session.get(AsyncTask, task.id).locked_until = utcnow() - timedelta(seconds=1)
        assert recover(factory, settings) == 1
        second = worker()
        assert Publisher(factory, settings).tick()
        deadline = time.monotonic() + 45
        status = None
        while time.monotonic() < deadline:
            assert second.poll() is None, "replacement Celery worker exited"
            with factory() as session:
                status = session.get(AsyncTask, task.id).status
                if status in {"succeeded", "failed", "cancelled"}:
                    break
            time.sleep(0.1)
        assert status == "succeeded"
        with factory() as session:
            saved = session.get(AIGenerationRecord, record.id).response_data["media_manifest"][0]
            asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
            assert saved["saved"] and asset.id == int(entry["asset_id"]) and asset.output_index == 2
            assert session.get(MediaFile, asset.media_id).byte_size == len(expected)
        assert source["calls"][-1] == ("bytes=8388608-16777215", '"original"')
        assert source["posts"] == []
        staging = f"generations/transfers/{task.id}/{record.id}/{entry['asset_id']}/"
        objects = list(storage.iter_objects(settings.minio_image_bucket, "generations/transfers/"))
        assert objects and all(item.object_name.startswith(staging) for item in objects)
        assert list(storage.iter_incomplete_uploads(settings.minio_image_bucket, staging)) == []
    finally:
        source["release"].set()
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(10)
        try:
            with celery.connection_for_write() as connection:
                channel = connection.channel()
                queue(channel).delete(if_unused=False, if_empty=False)
                Queue(queue.name + ".dead", channel=channel).delete(if_unused=False, if_empty=False)
                exchange(channel).delete(if_unused=False)
                dead_exchange(channel).delete(if_unused=False)
        finally:
            celery.close()
            temporary.cleanup()
