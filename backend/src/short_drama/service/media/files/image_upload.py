"""Inspect personal reference and business image uploads before storage."""

import hashlib
from dataclasses import dataclass
from tempfile import SpooledTemporaryFile

from PIL import Image, UnidentifiedImageError

from short_drama.core.exceptions import WorkflowError

MAX_UPLOAD_BYTES = 20 * 1024**2
MAX_IMAGE_PIXELS = 40_000_000
IMAGE_MIMES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


@dataclass
class InspectedUpload:
    stream: SpooledTemporaryFile
    byte_size: int
    checksum_sha256: str
    content_type: str
    width: int
    height: int


def inspect_image_upload(stream, _claimed_content_type=None):
    if not callable(getattr(stream, "read", None)):
        raise WorkflowError("invalid_image", "Upload requires a binary stream", 422)
    output = SpooledTemporaryFile(max_size=4 * 1024**2)
    digest = hashlib.sha256()
    total = 0
    while True:
        chunk = stream.read(min(1024**2, MAX_UPLOAD_BYTES + 1 - total))
        if not chunk:
            break
        if not isinstance(chunk, bytes):
            raise WorkflowError("invalid_image", "Upload requires a binary stream", 422)
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            output.close()
            raise WorkflowError("upload_too_large", "Image upload must not exceed 20 MiB", 413)
        digest.update(chunk)
        output.write(chunk)
    output.seek(0)
    try:
        with Image.open(output) as image:
            content_type = IMAGE_MIMES.get((image.format or "").upper())
            width, height = image.size
            if content_type is None:
                raise WorkflowError(
                    "invalid_image", "Only PNG, JPEG, or WebP images are supported", 422
                )
            if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                raise WorkflowError(
                    "invalid_image", "Decoded image must not exceed 40 million pixels", 422
                )
            image.verify()
    except WorkflowError:
        output.close()
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        output.close()
        raise WorkflowError(
            "invalid_image", "Only valid PNG, JPEG, or WebP images are supported", 422
        ) from None
    output.seek(0)
    return InspectedUpload(
        stream=output,
        byte_size=total,
        checksum_sha256=digest.hexdigest(),
        content_type=content_type,
        width=width,
        height=height,
    )
