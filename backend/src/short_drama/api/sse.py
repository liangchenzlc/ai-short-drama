"""Shared framing for JSON server-sent events."""

import json

SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


def sse_event(name: str, payload: dict, sequence: int = 0) -> str:
    prefix = f"id: {sequence}\n" if sequence else ""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"{prefix}event: {name}\ndata: {body}\n\n"
