"""Technical validation is deliberately separate from human voice/acting approval."""

import re
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

from short_drama.core.exceptions import WorkflowError
from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer, executable
from short_drama.service.media.processing.render_tools import checksum


@dataclass
class InspectedVideo:
    stream: BinaryIO
    byte_size: int
    checksum_sha256: str
    content_type: str
    metadata: dict


@contextmanager
def inspect_video_upload(stream, settings):
    """Bounded local copy and the existing v2 probe; no native dialogue/audio approval."""
    with TemporaryDirectory() as temp:
        path = Path(temp) / "upload"
        size = 0
        with path.open("wb") as output:
            while chunk := stream.read(min(1024**2, settings.render_max_source_bytes + 1 - size)):
                size += len(chunk)
                if size > settings.render_max_source_bytes:
                    raise WorkflowError("upload_too_large", "视频超过素材大小上限", 413)
                output.write(chunk)
        with path.open("rb") as source:
            head = source.read(4096)
        brand = head[8:12] if head[4:8] == b"ftyp" else None
        if brand == b"qt  ":
            mime = "video/quicktime"
        elif brand in {
            b"isom",
            b"iso2",
            b"iso3",
            b"iso4",
            b"iso5",
            b"iso6",
            b"iso7",
            b"iso8",
            b"iso9",
            b"mp41",
            b"mp42",
            b"avc1",
            b"dash",
            b"M4V ",
            b"MSNV",
        }:
            mime = "video/mp4"
        elif head.startswith(b"\x1aE\xdf\xa3") and b"webm" in head:
            mime = "video/webm"
        else:
            raise WorkflowError("invalid_video", "仅支持有效的 MP4、MOV 或 WebM 视频", 422)
        try:
            metadata = VideoRenderer(settings).probe(path)
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
            raise WorkflowError("invalid_video", "视频缺少有效画面或实际时长", 422) from None
        with path.open("rb") as source:
            yield InspectedVideo(source, size, checksum(path), mime, metadata)


def inspect_native_video(data, settings, dialogue_required):
    with TemporaryDirectory() as temp:
        path = Path(temp) / "result.mp4"
        path.write_bytes(data)
        info = VideoRenderer(settings).probe(path)
        args = [
            executable(settings.render_ffmpeg_path),
            "-nostdin",
            "-v",
            "info",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(path),
        ]
        if info["has_audio"]:
            args += ["-af", "volumedetect"]
        decoded = subprocess.run(
            args + ["-f", "null", "-"],
            capture_output=True,
            timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if decoded.returncode:
            raise ValueError("生成视频无法完整解码")
        peak = re.search(r"max_volume:\s*([-\w.]+) dB", decoded.stderr.decode(errors="replace"))
        audible = bool(info["has_audio"] and peak and float(peak[1]) > -60)
        info["native_quality"] = {
            "technical_pass": not dialogue_required or audible,
            "dialogue_required": dialogue_required,
            "issue": "missing_or_silent_audio" if dialogue_required and not audible else None,
            "voice_fidelity": "requires_human_review",
            "decode": "passed",
        }
        return info
