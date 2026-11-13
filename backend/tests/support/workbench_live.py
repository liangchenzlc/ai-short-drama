"""Task21 real storage and authenticated HTTP fixtures; no provider or storage doubles."""

import hashlib
import json
import subprocess
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from minio.versioningconfig import ENABLED, VersioningConfig

from short_drama.core.config import Settings
from short_drama.core.identity import token_hash
from short_drama.core.time import utcnow
from short_drama.domain.identity.accounts.user import UserSession
from short_drama.main import create_app
from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer, executable
from short_drama.storage.minio import MinioStorage
from tests.support.integration.identity import session_factory
from tests.unit.standard.assembly.test_project_assembly import make_sample


class NamespacedMinio(MinioStorage):
    """Route only fixture puts; reads/removal still use actual production locators and SDK."""

    def __init__(self, settings):
        super().__init__(settings)
        self.prefix = f"task21/{uuid4().hex}/"
        self.receipts = []
        self.hashes = []
        self.deleted = []
        self.fixed_key = None
        self.after_put = None

    def put(self, bucket, key, data, length, content_type):
        key = self.fixed_key or self.prefix + key
        position = data.tell()
        digest = hashlib.sha256(data.read()).hexdigest()
        data.seek(position)
        stored = super().put(bucket, key, data, length, content_type)
        self.receipts.append(stored)
        self.hashes.append(digest)
        if self.after_put:
            callback, self.after_put = self.after_put, None
            callback()
        return stored

    def remove(self, bucket, key, version_id=None):
        super().remove(bucket, key, version_id)
        self.deleted.append((bucket, key, version_id))


def write_evidence(name, value):
    output = Path(__file__).resolve().parents[3] / ".runtime/workbench-acceptance"
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"task21-{name}-{uuid4().hex}.json"
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


@contextmanager
def live_storage(*, versioned=False):
    settings = Settings(auth_enabled=True, agent_enabled=False, public_origin="https://testserver")
    bucket = f"task21-{uuid4().hex}" if versioned else None
    if bucket:
        settings = settings.model_copy(
            update={"minio_image_bucket": bucket, "minio_video_bucket": bucket}
        )
    storage = NamespacedMinio(settings)
    evidence = {
        "prefix": storage.prefix,
        "temporary_bucket": bucket,
        "routing": "test-local put namespace",
    }
    try:
        if bucket:
            storage.client.make_bucket(bucket)
            storage.client.set_bucket_versioning(bucket, VersioningConfig(ENABLED))
        assert storage.check_buckets()["video"] == "ok"
        evidence["versioning"] = {
            name: storage.client.get_bucket_versioning(name).status
            for name in {settings.minio_image_bucket, settings.minio_video_bucket}
        }
        yield settings, storage, evidence
    finally:
        evidence["objects"] = [
            receipt.model_dump(mode="json") | {"sha256": digest}
            for receipt, digest in zip(storage.receipts, storage.hashes, strict=True)
        ]
        evidence["production_removals"] = list(storage.deleted)
        for receipt in storage.receipts:
            identity = (receipt.bucket, receipt.object_name, receipt.version_id)
            if identity not in storage.deleted:
                storage.remove(*identity)
        if bucket:
            assert not list(
                storage.client.list_objects(bucket, recursive=True, include_version=True)
            )
            storage.client.remove_bucket(bucket)
            evidence["temporary_bucket_removed"] = True
        evidence["cleanup_removals"] = list(storage.deleted)
        write_evidence("live-storage", evidence)
        storage.close()


@contextmanager
def authenticated_client(engine, settings, storage):
    """A single fresh test account session, without application lifespan/default DB access."""
    factory = session_factory(engine)
    cookie, csrf = uuid4().hex, uuid4().hex
    with factory.begin() as session:
        session.add(
            UserSession(
                id=9,
                user_id=1,
                token_hash=token_hash(cookie),
                csrf_hash=token_hash(csrf),
                expires_at=utcnow() + timedelta(days=1),
                created_at=utcnow(),
            )
        )
    app = create_app(settings)
    app.state.session_factory, app.state.storage = factory, storage
    client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    client.cookies.set("sd_session", cookie)
    client.headers.update({"Origin": "https://testserver", "X-CSRF-Token": csrf})
    try:
        yield client, factory
    finally:
        client.close()


def request(client, method, path, *, status=200, **kwargs):
    response = client.request(method, path, **kwargs)
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def decode_video(settings, path):
    # Fail explicitly if FFprobe is absent; this evidence never claims the FFmpeg fallback.
    executable(settings.render_ffprobe_path)
    metadata = VideoRenderer(settings).probe(path)
    subprocess.run(
        [
            executable(settings.render_ffmpeg_path),
            "-v",
            "error",
            "-i",
            str(path),
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )
    return metadata


def media_samples(settings, tmp_path):
    result = []
    for color in ("red", "blue"):
        path = tmp_path / f"{color}.mp4"
        make_sample(path, color)
        result.append((path.read_bytes(), decode_video(settings, path)))
    return result


def read_http(url):
    try:
        response = httpx.get(url, timeout=30, follow_redirects=True)
    except httpx.HTTPError:
        pytest.fail("Actual signed media HTTP read failed (URL withheld)", pytrace=False)
    assert response.status_code == 200
    return response.content
