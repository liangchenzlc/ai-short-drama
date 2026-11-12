from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from short_drama.core.exceptions import BusinessError
from short_drama.service.media.files.image_upload import inspect_image_upload


def image_bytes(format_name="PNG", size=(2, 3)):
    output = BytesIO()
    Image.new("RGB", size, "red").save(output, format=format_name)
    return output.getvalue()


def test_upload_validation_derives_mime_dimensions_size_and_checksum():
    data = image_bytes("PNG", (4, 5))
    inspected = inspect_image_upload(BytesIO(data), "wrong/type")
    assert (inspected.content_type, inspected.width, inspected.height) == ("image/png", 4, 5)
    assert inspected.byte_size == len(data)
    assert len(inspected.checksum_sha256) == 64
    assert inspected.stream.read() == data


def test_upload_validation_rejects_invalid_or_oversized_input_before_storage():
    with pytest.raises(BusinessError, match="PNG, JPEG, or WebP"):
        inspect_image_upload(BytesIO(b"not an image"), "image/png")

    with pytest.raises(BusinessError, match="20 MiB"):
        inspect_image_upload(BytesIO(b"x" * (20 * 1024**2 + 1)), "image/png")


def test_upload_validation_rejects_more_than_forty_million_pixels(monkeypatch):
    class FakeImage:
        format = "PNG"
        size = (8000, 5001)

        def verify(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

    monkeypatch.setattr(
        "short_drama.service.media.files.image_upload.Image.open", lambda _: FakeImage()
    )
    with pytest.raises(BusinessError, match="40 million"):
        inspect_image_upload(BytesIO(b"valid-enough-for-the-fake"), "image/png")


def test_compensation_deletes_only_the_new_uploaded_version_on_database_failure(monkeypatch):
    from short_drama.service.generations.references.task_references import TaskReferenceService

    data = image_bytes()
    stored = SimpleNamespace(
        storage_locator="minio://images/new.png",
        size=len(data),
        content_type="image/png",
        version_id="v1",
    )
    storage = SimpleNamespace(upload=lambda *_args, **_kwargs: stored)
    deleted = []
    storage.delete = lambda locator, *, version_id=None: deleted.append((locator, version_id))
    service = TaskReferenceService(SimpleNamespace(), SimpleNamespace(), storage)
    monkeypatch.setattr(service, "_storage_locator_exists", lambda _locator: False)
    monkeypatch.setattr(
        service, "_persist_upload", lambda *_args: (_ for _ in ()).throw(RuntimeError())
    )

    with pytest.raises(RuntimeError):
        service.upload(BytesIO(data), len(data), "image.png", "image/png")
    assert deleted == [("minio://images/new.png", "v1")]


@pytest.mark.parametrize(
    "lookup",
    [lambda _locator: True, lambda _locator: (_ for _ in ()).throw(RuntimeError())],
)
def test_uncertain_database_outcome_retains_uploaded_object(monkeypatch, lookup):
    from short_drama.service.generations.references.task_references import TaskReferenceService

    data = image_bytes()
    stored = SimpleNamespace(
        storage_locator="minio://images/uncertain.png",
        size=len(data),
        content_type="image/png",
        version_id="v2",
    )
    deleted = []
    storage = SimpleNamespace(
        upload=lambda *_args, **_kwargs: stored,
        delete=lambda locator, *, version_id=None: deleted.append((locator, version_id)),
    )
    service = TaskReferenceService(SimpleNamespace(), SimpleNamespace(), storage)
    monkeypatch.setattr(
        service, "_persist_upload", lambda *_args: (_ for _ in ()).throw(RuntimeError())
    )
    monkeypatch.setattr(service, "_storage_locator_exists", lookup)

    with pytest.raises(RuntimeError):
        service.upload(BytesIO(data), len(data), "image.png", "image/png")
    assert deleted == []
