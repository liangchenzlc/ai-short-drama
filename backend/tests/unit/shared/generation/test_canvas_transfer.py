"""Range responses must describe the same complete source before bytes are combined."""

from contextlib import contextmanager
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from tests.unit.shared.generation.test_generation_adapters import gateway as gateway
from tests.unit.shared.generation.test_generation_adapters import provider as provider


def validator():
    assert find_spec("short_drama.service.generations.results.transfer") is not None
    from short_drama.service.generations.results.transfer import validate_range_response

    return validate_range_response


@pytest.mark.parametrize(
    ("status", "headers", "offset", "etag", "action"),
    [
        (
            206,
            {"ETag": '"v1"', "Content-Range": "bytes 0-7/12", "Content-Length": "8"},
            0,
            None,
            "range",
        ),
        (
            206,
            {"ETag": '"v1"', "Content-Range": "bytes 8-11/12", "Content-Length": "4"},
            8,
            '"v1"',
            "range",
        ),
        (206, {"ETag": '"v2"', "Content-Range": "bytes 8-11/12"}, 8, '"v1"', "restart"),
        (206, {"ETag": 'W/"v1"', "Content-Range": "bytes 0-7/12"}, 0, None, "restart"),
        (206, {"ETag": '"v1", "v2"', "Content-Range": "bytes 0-7/12"}, 0, None, "restart"),
        (206, {"Content-Range": "bytes 0-7/12"}, 0, None, "restart"),
        (206, {"ETag": '"v1"', "Content-Range": "bytes 7-11/12"}, 8, '"v1"', "restart"),
        (206, {"ETag": '"v1"', "Content-Range": "bytes 8-11/13"}, 8, '"v1"', "restart"),
        (
            206,
            {"ETag": '"v1"', "Content-Range": "bytes 8-11/12", "Content-Length": "3"},
            8,
            '"v1"',
            "restart",
        ),
        (
            206,
            {"ETag": '"v1"', "Content-Range": "bytes 8-11/12", "Content-Encoding": "gzip"},
            8,
            '"v1"',
            "restart",
        ),
        (200, {"Content-Encoding": "gzip"}, 0, None, "restart"),
        (200, {"Content-Length": "12"}, 8, '"v1"', "restart"),
        (200, {"Content-Length": "12"}, 0, None, "full"),
        (200, {}, 0, None, "full"),
        (416, {}, 8, '"v1"', "restart"),
    ],
)
def test_range_requires_strong_unchanged_version_and_exact_boundaries(
    status, headers, offset, etag, action
):
    result = validator()(status, headers, offset, etag, 12 if offset else None, 8, 32)
    assert result.action == action
    if action == "range":
        assert result.total == 12
        assert result.etag == '"v1"'
    if action == "full" and not headers:
        assert result.total is None


def test_range_rejects_declared_output_larger_than_media_limit():
    from short_drama.ai import GenerationError

    with pytest.raises(GenerationError, match="response_too_large"):
        validator()(200, {"Content-Length": "33"}, 0, None, None, 8, 32)


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_encoded_full_fallback_keeps_uncompressed_size_unknown(encoding):
    result = validator()(
        200,
        {"Content-Encoding": encoding, "Content-Length": "7"},
        0,
        None,
        None,
        8,
        32,
        allow_encoded=True,
    )
    assert result.action == "full" and result.total is None and result.length is None


def test_decoded_http_body_is_limited_even_when_compressed_body_is_small(gateway, provider):
    import gzip

    from short_drama.ai import GenerationError

    base, state, _ = provider
    state.update(raw=gzip.compress(b"x" * 101), headers={"Content-Encoding": "gzip"})
    received = []
    with pytest.raises(GenerationError, match="response_too_large"):
        gateway.download_media_stream(
            base + "/result",
            100,
            offset=0,
            chunk_size=None,
            etag=None,
            on_headers=lambda *_args: None,
            on_chunk=received.append,
        )
    assert sum(map(len, received)) <= 100


def test_compressed_content_length_is_not_the_decoded_media_size(gateway, provider):
    import gzip

    base, state, _ = provider
    content = b"x" * 30
    compressed = gzip.compress(content, compresslevel=0)
    assert len(compressed) > 40
    state.update(raw=compressed, headers={"Content-Encoding": "gzip"})
    received = []
    gateway.download_media_stream(
        base + "/result",
        40,
        offset=0,
        chunk_size=None,
        etag=None,
        on_headers=lambda *_args: None,
        on_chunk=received.append,
    )
    assert b"".join(received) == content


@pytest.mark.parametrize("same_origin", [True, False])
def test_streamed_range_preserves_provider_credential_boundary(gateway, provider, same_origin):
    from short_drama.ai.gateway.canvas_credentials import CanvasCredentials

    base, state, calls = provider
    state.update(status=206, raw=b"efgh", headers={"Content-Range": "bytes 4-7/8", "ETag": '"v1"'})
    snapshot = {
        "base_url": base if same_origin else "https://provider.example",
        "service_type": "video",
        "model_key": "fixture",
        "canvas_auth_version": 1,
        "canvas_auth_scene": "canvas_node",
        "capability_cache": {"adapter": "canvas_openai_videos.v1"},
    }
    headers_seen = []
    data = []
    targets = []
    gateway.download_media_stream(
        base + "/result",
        1024,
        offset=4,
        chunk_size=4,
        etag='"v1"',
        on_headers=lambda status, headers: headers_seen.append((status, headers)),
        on_chunk=data.append,
        on_target=targets.append,
        snapshot=snapshot,
        credential=CanvasCredentials(
            apiKey="secret", headers=[{"name": "Accept-Encoding", "value": "gzip"}]
        ),
    )
    assert b"".join(data) == b"efgh"
    assert headers_seen[0][0] == 206
    assert calls[0][2]["Range"] == "bytes=4-7"
    assert calls[0][2]["If-Range"] == '"v1"'
    assert calls[0][2]["Accept-Encoding"] == "identity"
    assert ("Authorization" in calls[0][2]) is same_origin
    assert targets == [sha256((base + "/result").encode()).hexdigest()]


def test_restart_after_last_part_retains_source_mime_for_runninghub(monkeypatch):
    from short_drama.service.generations.results.transfer import CanvasTransfer

    url = "https://provider.example/result?signature=private"
    content = b"already-verified-part"
    prefix = "generations/transfers/11/12/13/"

    class Storage:
        @contextmanager
        def open(self, bucket, key):
            assert bucket == "images" and key == prefix + "attempt/part"
            yield SimpleNamespace(stream=lambda _size: iter([content]))

    archive = SimpleNamespace(
        storage=Storage(),
        settings=SimpleNamespace(
            minio_image_bucket="images", minio_video_bucket="videos", minio_audio_bucket="audios"
        ),
    )
    entry = {
        "asset_id": "13",
        "media_type": "image",
        "output_index": 1,
        "transfer": {
            "source_hash": sha256(url.encode()).hexdigest(),
            "target_hash": sha256(url.encode()).hexdigest(),
            "resumable": True,
            "etag": '"v1"',
            "mime": "image/png",
            "total_bytes": len(content),
            "downloaded_bytes": len(content),
            "uploaded_bytes": len(content),
            "parts": [
                {
                    "key": prefix + "attempt/part",
                    "size": len(content),
                    "checksum": sha256(content).hexdigest(),
                }
            ],
        },
    }
    transfer = CanvasTransfer(
        archive, SimpleNamespace(id=11), SimpleNamespace(id=12), entry, 1, "t", None
    )
    monkeypatch.setattr(transfer, "checkpoint", lambda: None)
    with TemporaryDirectory() as directory:
        target = Path(directory) / "verified-media"
        assert transfer.download(url, 100, {}, target) == ("image/png", sha256(content).hexdigest())
        assert target.read_bytes() == content


def test_verify_large_result_streams_to_disk_with_bounded_memory():
    import tracemalloc

    from short_drama.service.generations.results.transfer import CHUNK_SIZE, CanvasTransfer

    block = b"x" * 65536
    part_hash = sha256()
    whole_hash = sha256()
    for _ in range(CHUNK_SIZE // len(block)):
        part_hash.update(block)
    prefix = "generations/transfers/11/12/13/"

    class Storage:
        @contextmanager
        def open(self, _bucket, _key):
            yield SimpleNamespace(
                stream=lambda _size: (block for _ in range(CHUNK_SIZE // len(block)))
            )

    archive = SimpleNamespace(
        storage=Storage(),
        settings=SimpleNamespace(
            minio_image_bucket="images", minio_video_bucket="videos", minio_audio_bucket="audios"
        ),
    )
    entry = {"asset_id": "13", "media_type": "video", "output_index": 1}
    transfer = CanvasTransfer(
        archive, SimpleNamespace(id=11), SimpleNamespace(id=12), entry, 1, "t", None
    )
    transfer.state = {
        "total_bytes": 8 * CHUNK_SIZE,
        "uploaded_bytes": 8 * CHUNK_SIZE,
        "parts": [
            {
                "key": prefix + f"{index:032x}/part",
                "size": CHUNK_SIZE,
                "checksum": part_hash.hexdigest(),
            }
            for index in range(8)
        ],
    }
    for _ in range(8 * CHUNK_SIZE // len(block)):
        whole_hash.update(block)
    with TemporaryDirectory() as directory:
        target = Path(directory) / "media"
        tracemalloc.start()
        try:
            with target.open("wb") as output:
                checksum = transfer.verify_parts(8 * CHUNK_SIZE, output)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert checksum == whole_hash.hexdigest() and target.stat().st_size == 8 * CHUNK_SIZE
        assert peak < 4 * 1024**2


def test_video_inspection_probes_existing_file_without_second_temporary_copy(monkeypatch):
    import shutil

    from short_drama.core.config import Settings
    from short_drama.service.canvas.resources import resource_io
    from short_drama.service.generations.results.archive import GenerationArchive

    if shutil.which("ffprobe") is None:
        pytest.skip("ffprobe is required for real video inspection")
    path = Path(__file__).resolve().parents[5] / "frontend/e2e/media/fixtures/asset-preview.mp4"

    def forbid_copy(*_args, **_kwargs):
        raise AssertionError("video inspection created another temporary copy")

    monkeypatch.setattr(resource_io, "TemporaryDirectory", forbid_copy)
    archive = GenerationArchive(None, Settings(_env_file=None), None, None)
    entry = {"asset_id": "13", "media_type": "video"}
    meta = archive._describe_canvas_file(
        SimpleNamespace(id=11), SimpleNamespace(id=12, request_data={}), entry, path, "fixture-hash"
    )
    assert (meta["width"], meta["height"], meta["duration_ms"]) == (160, 90, 2000)
    assert meta["mime"] == "video/mp4" and meta["video_metadata"]["has_audio"] is True


def test_existing_video_stream_probe_keeps_metadata_and_rewinds_input():
    import shutil

    from short_drama.core.config import Settings
    from short_drama.service.canvas.resources.resource_io import probe_resource, probe_resource_file

    if shutil.which("ffprobe") is None:
        pytest.skip("ffprobe is required for real video inspection")
    path = Path(__file__).resolve().parents[5] / "frontend/e2e/media/fixtures/asset-preview.mp4"
    settings = Settings(_env_file=None)
    with path.open("rb") as stream:
        stream.read(10)
        original = probe_resource(stream, "video", settings)
        assert stream.tell() == 0
    assert original == probe_resource_file(path, "video", settings)
