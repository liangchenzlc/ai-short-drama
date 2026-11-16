import hashlib
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest

from short_drama.service.base import utcnow
from short_drama.service.canvas.resources.resource import CHUNK_SIZE
from short_drama.service.canvas.timeline.rendering.render_archive import CanvasRenderArchiveService
from short_drama.service.canvas.tools.depth.depth_archive import CanvasDepthArchiveService
from short_drama.service.creation.assembly.rendering.renderer import RenderCancelled


@pytest.fixture(params=[CanvasRenderArchiveService, CanvasDepthArchiveService])
def archive(request):
    service = object.__new__(request.param)
    service.canvases = SimpleNamespace(actor_id=7)
    service.job_id, service.project_id, service.canvas_id = 12, 8, 9
    service._transaction = lambda **_: nullcontext()
    is_render = request.param is CanvasRenderArchiveService
    upload = SimpleNamespace(
        id=10,
        user_id=7,
        project_id=8,
        canvas_id=9,
        mode="chunked",
        status="pending",
        idempotency_hash=hashlib.sha256(
            ("canvas-render:12:0" if is_render else "depth:12").encode()
        ).hexdigest(),
        declared_json={
            "kind": "video",
            "file_name": "timeline-render.mp4" if is_render else "depth-action-reference.mp4",
        },
        byte_size=CHUNK_SIZE + 1,
        expires_at=utcnow() - timedelta(minutes=1),
        media_id=11,
    )
    service.resources = SimpleNamespace(by_key=lambda *_: upload, chunks=lambda _: [])
    service._lease = lambda: None
    return service, upload, "时间线成片" if is_render else "深度视频"


@pytest.mark.parametrize(
    "parts,ready,completed",
    [
        ([], False, False),
        ([0], False, False),
        ([0, 2], False, False),
        ([0, 1], False, True),
        ([], True, True),
    ],
)
def test_recovery_renews_incomplete_upload_and_completes_only_contiguous_chunks(
    archive, parts, ready, completed
):
    service, upload, _ = archive
    upload.status = "ready" if ready else "pending"
    expired = upload.expires_at
    service.resources.chunks = lambda _: [SimpleNamespace(chunk_index=index) for index in parts]
    completed_ids = []

    def complete(identifier):
        completed_ids.append(identifier)
        return {"id": "11"}

    service.complete = complete
    before = utcnow()
    result = service.recover()
    assert result == ({"id": "11"} if completed else None)
    assert completed_ids == ([10] if completed else [])
    if ready:
        assert upload.expires_at == expired
    else:
        assert (
            before + timedelta(minutes=89) < upload.expires_at <= utcnow() + timedelta(minutes=90)
        )


def test_recovery_checks_lease_before_lookup_and_never_completes_foreign_identity(archive):
    service, upload, label = archive
    upload.user_id = 99
    with pytest.raises(RuntimeError, match=f"^{label}归档身份校验失败$"):
        service.recover()

    def expired():
        raise RenderCancelled()

    service._lease = expired
    with pytest.raises(RenderCancelled):
        service.recover()


def test_snapshot_rejects_uncommitted_or_mismatched_receipts(archive):
    service, upload, label = archive
    for status, resource_id in [("pending", "11"), ("ready", "12")]:
        upload.status = status
        with pytest.raises(RuntimeError, match=f"^{label}归档回执校验失败$"):
            service.snapshot(resource_id)


def test_store_keeps_reserved_key_chunk_order_and_progress(archive, tmp_path):
    service, _upload, label = archive
    path = tmp_path / "output.mp4"
    path.write_bytes(b"a" * CHUNK_SIZE + b"b")
    rendered = SimpleNamespace(
        path=path, size=CHUNK_SIZE + 1, width=320, height=180, duration_ms=1000
    )
    requests, parts, progress = [], [], []

    def start(request, key, canvas_key):
        requests.append((request, key, canvas_key))
        return {"upload_id": "10", "chunk_count": 2}

    service.start = start
    service.put_chunk = lambda identifier, index, data: parts.append((identifier, index, data))
    service.complete = lambda identifier: {"id": "11"}
    assert service.store(rendered, "canvas", lambda *item: progress.append(item)) == {"id": "11"}
    request, key, canvas_key = requests[0]
    is_render = label == "时间线成片"
    assert key == ("canvas-render:12:0" if is_render else "depth:12")
    assert canvas_key == "canvas"
    assert (request.width, request.height) == ((320, 180) if is_render else (1920, 1080))
    assert parts == [("10", 0, b"a" * CHUNK_SIZE), ("10", 1, b"b")]
    text = "写入资源…" if is_render else "保存到素材库"
    assert progress == [(text, 92, True), (text, 94, True), (text, 94, True), (text, 96, True)]
