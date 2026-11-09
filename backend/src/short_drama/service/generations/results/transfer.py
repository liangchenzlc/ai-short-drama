"""Recoverable transfer of generated canvas media."""

import hashlib
import re
import time
from copy import deepcopy
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from tempfile import gettempdir
from uuid import uuid4

from short_drama.ai import GenerationError
from short_drama.core.exceptions import NotFound
from short_drama.dao.generations.runtime.lifecycle import LeaseLost
from short_drama.domain import AIGenerationRecord
from short_drama.service.base import utcnow

CHUNK_SIZE = 8 * 1024**2


def transfer_temp_root():
    return Path(gettempdir()) / "short-drama-canvas-transfers"


@dataclass(frozen=True)
class RangeResponse:
    action: str
    total: int | None = None
    etag: str | None = None
    length: int | None = None


def validate_range_response(
    status, headers, offset, etag, previous_total, chunk_size, limit, *, allow_encoded=False
):
    headers = {key.lower(): value for key, value in headers.items()}
    encoding = headers.get("content-encoding", "identity").strip().lower()
    if encoding != "identity":
        if allow_encoded and status == 200 and offset == 0 and encoding in {"gzip", "deflate"}:
            return RangeResponse("full")
        return RangeResponse("restart")
    length = headers.get("content-length")
    if length is not None:
        if not length.isdecimal():
            raise GenerationError("download_failed")
        length = int(length)
    if status == 200:
        if length is not None and length > limit:
            raise GenerationError("response_too_large")
        return RangeResponse("restart" if offset else "full", total=length, length=length)
    if status == 416:
        return RangeResponse("restart")
    if status != 206:
        raise GenerationError("download_failed", retryable=status == 429 or status >= 500)
    strong = headers.get("etag", "")
    content_range = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", headers.get("content-range", ""))
    if len(strong) > 1024 or not re.fullmatch(r'"[\x21\x23-\x7e\x80-\xff]*"', strong):
        return RangeResponse("restart")
    if not content_range:
        return RangeResponse("restart")
    start, end, total = map(int, content_range.groups())
    if total > limit:
        raise GenerationError("response_too_large")
    if (
        total <= 0
        or start != offset
        or end != min(offset + chunk_size, total) - 1
        or etag is not None
        and strong != etag
        or previous_total is not None
        and total != previous_total
        or length is not None
        and length != end - start + 1
    ):
        return RangeResponse("restart")
    return RangeResponse("range", total=total, etag=strong, length=end - start + 1)


class RestartDownload(Exception):
    pass


class CanvasTransfer:
    def __init__(self, archive, task, record, entry, version, token, ownership_check):
        self.archive, self.task, self.record, self.entry = archive, task, record, entry
        self.version, self.token, self.ownership_check = version, token, ownership_check
        self.storage = archive.storage
        self.bucket = {
            "image": archive.settings.minio_image_bucket,
            "video": archive.settings.minio_video_bucket,
            "audio": archive.settings.minio_audio_bucket,
        }[entry["media_type"]]
        self.prefix = f"generations/transfers/{task.id}/{record.id}/{entry['asset_id']}/"
        self.state = {}
        self.mime = "application/octet-stream"
        self.last_progress = 0.0

    def checkpoint(self):
        with self.archive.factory.begin() as session:
            self.ownership_check(session, self.task.id, self.version, self.token)
            record = session.get(AIGenerationRecord, self.record.id)
            data = deepcopy(record.response_data or {})
            current = next(
                (
                    item
                    for item in data.get("media_manifest", [])
                    if item["output_index"] == self.entry["output_index"]
                ),
                None,
            )
            if (
                current is None
                or current["asset_id"] != self.entry["asset_id"]
                or current.get("source_cipher") != self.entry.get("source_cipher")
                or current.get("saved")
            ):
                raise LeaseLost()
            current["transfer"] = deepcopy(self.state)
            record.response_data = data
            record.updated_at = utcnow()

    def reset(self, source_hash):
        self.state = {
            "phase": "download",
            "downloaded_bytes": 0,
            "uploaded_bytes": 0,
            "total_bytes": None,
            "source_hash": source_hash,
            "etag": None,
            "parts": [],
            "resumable": False,
        }
        self.checkpoint()

    def upload(self, data):
        self.state["phase"] = "upload"
        self.checkpoint()
        key = f"{self.prefix}{uuid4().hex}/part"
        self.storage.put(
            self.bucket, key, BytesIO(data), len(data), "application/octet-stream", single_part=True
        )
        if self.storage.stat(self.bucket, key).size != len(data):
            raise ValueError("Transfer part size changed")
        self.state["parts"].append(
            {
                "key": key,
                "size": len(data),
                "checksum": hashlib.sha256(data).hexdigest(),
            }
        )
        self.state["uploaded_bytes"] += len(data)
        self.state["phase"] = "download"
        self.checkpoint()

    def verify_parts(self, limit, target=None):
        parts = self.state.get("parts", [])
        total = self.state.get("total_bytes")
        expected = self.state.get("uploaded_bytes")
        if (
            type(total) is not int
            or not 0 < total <= limit
            or type(expected) is not int
            or not 0 <= expected <= total
            or sum(part["size"] for part in parts) != expected
        ):
            return None
        digest = hashlib.sha256()
        received = 0
        for index, part in enumerate(parts):
            size = part["size"]
            if (
                not part["key"].startswith(self.prefix)
                or not 0 < size <= CHUNK_SIZE
                or size < CHUNK_SIZE
                and received + size != total
                or index < len(parts) - 1
                and size != CHUNK_SIZE
            ):
                return None
            actual = 0
            part_digest = hashlib.sha256()
            try:
                with self.storage.open(self.bucket, part["key"]) as stream:
                    for chunk in stream.stream(65536):
                        actual += len(chunk)
                        if actual > size:
                            return None
                        part_digest.update(chunk)
                        digest.update(chunk)
                        if target is not None:
                            target.write(chunk)
            except NotFound:
                return None
            if actual != size or part_digest.hexdigest() != part["checksum"]:
                return None
            received += actual
        return digest.hexdigest()

    def download(self, url, limit, options, path, *, allow_empty=False):
        source_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
        previous = deepcopy(self.entry.get("transfer") or {})
        if (
            previous.get("source_hash") == source_hash
            and previous.get("resumable")
            and previous.get("target_hash")
        ):
            self.state = previous
            if self.verify_parts(limit) is None:
                self.reset(source_hash)
            else:
                self.mime = previous.get("mime", "application/octet-stream")
                self.state["downloaded_bytes"] = self.state["uploaded_bytes"]
                self.state["phase"] = "download"
                self.checkpoint()
        else:
            self.reset(source_hash)
        full_request = False
        while (
            self.state["total_bytes"] is None
            or self.state["uploaded_bytes"] < self.state["total_bytes"]
        ):
            try:
                self.fetch_part(url, limit, options, full_request, allow_empty)
            except RestartDownload:
                if full_request:
                    raise GenerationError("download_failed") from None
                self.reset(source_hash)
                full_request = True
        self.state["phase"] = "verify"
        self.checkpoint()
        if allow_empty and self.state["total_bytes"] == 0:
            path.touch()
            return self.mime, hashlib.sha256(b"").hexdigest()
        with path.open("wb") as target:
            checksum = self.verify_parts(limit, target)
        if checksum is None or path.stat().st_size != self.state["total_bytes"]:
            raise ValueError("Transfer data changed")
        return self.mime, checksum

    def fetch_part(self, url, limit, options, full_request, allow_empty):
        offset = self.state["uploaded_bytes"]
        buffer = bytearray()
        received = 0
        response = None

        def target(identity):
            if self.state.get("target_hash") not in (None, identity):
                raise RestartDownload()
            self.state["target_hash"] = identity

        def headers(status, values):
            nonlocal response
            response = validate_range_response(
                status,
                values,
                offset,
                self.state["etag"],
                self.state["total_bytes"],
                CHUNK_SIZE,
                limit,
                allow_encoded=full_request,
            )
            if response.action == "restart" or full_request and response.action != "full":
                raise RestartDownload()
            self.mime = (
                next(
                    (value for key, value in values.items() if key.lower() == "content-type"),
                    "application/octet-stream",
                )
                .split(";", 1)[0]
                .strip()
                .lower()
            )
            self.state.update(
                total_bytes=response.total,
                etag=response.etag,
                resumable=response.action == "range",
                mime=self.mime,
            )
            self.checkpoint()

        def chunk(data):
            nonlocal received
            received += len(data)
            buffer.extend(data)
            self.state["downloaded_bytes"] = offset + received
            if time.monotonic() - self.last_progress >= 1:
                self.checkpoint()
                self.last_progress = time.monotonic()
            if response.action == "full" and len(buffer) >= CHUNK_SIZE:
                self.upload(bytes(buffer[:CHUNK_SIZE]))
                del buffer[:CHUNK_SIZE]

        self.archive.gateway.download_media_stream(
            url,
            limit,
            offset=offset,
            chunk_size=None if full_request else CHUNK_SIZE,
            etag=self.state["etag"],
            on_headers=headers,
            on_chunk=chunk,
            on_target=target,
            canvas_video=self.task.service_type == "video",
            **options,
        )
        if response.length is not None and received != response.length:
            raise GenerationError("transport_error", retryable=True)
        if not received:
            if allow_empty and response.action == "full" and response.length in (None, 0):
                self.state["total_bytes"] = 0
                self.checkpoint()
                return
            raise GenerationError("download_failed")
        if buffer:
            self.upload(bytes(buffer))
        if response.action == "full":
            self.state["total_bytes"] = received
            self.checkpoint()

    def finalize(self, meta):
        from short_drama.storage.models import ObjectLocation

        target = ObjectLocation.parse(
            meta["locator"],
            {
                self.archive.settings.minio_image_bucket,
                self.archive.settings.minio_video_bucket,
                self.archive.settings.minio_audio_bucket,
            },
        )
        assembled = f"{self.prefix}{uuid4().hex}/assembled"
        result = self.storage.compose(
            self.bucket, [part["key"] for part in self.state["parts"]], assembled, meta["mime"]
        )
        if result.size != meta["byte_size"]:
            raise ValueError("Composed transfer size changed")
        self.checkpoint()
        result = self.storage.copy(
            target.bucket, assembled, target.object_name, source_bucket=self.bucket
        )
        if result.size != meta["byte_size"]:
            raise ValueError("Archived transfer size changed")
        self.checkpoint()
