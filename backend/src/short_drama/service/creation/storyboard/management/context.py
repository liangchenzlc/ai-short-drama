"""Canonical creative context used for shot image generation and adoption."""

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

from short_drama.schemas.base import parse_identifier

SHOT_CONTEXT_VERSION = "shot-context-v2"


def _value(asset: Mapping[str, Any] | object, name: str, default=None):
    if isinstance(asset, Mapping):
        return asset.get(name, default)
    return getattr(asset, name, default)


def _subject(asset):
    from short_drama.service.creation.assets.images.image_context import subject_content

    subject = _value(asset, "subject")
    return dict(subject) if isinstance(subject, Mapping) else subject_content(subject)


def normalize_shot_context(
    *,
    shot_id: int,
    workspace_id: int,
    episode_id: int,
    script: str,
    duration_ms: int,
    assets: Iterable[Mapping[str, Any] | object],
    reference_media_ids: Iterable[str] = (),
    details: Mapping[str, str] | None = None,
    title: str = "",
    shot_size: str | None = None,
) -> dict[str, Any]:
    """Return the canonical, URL-free context of this stable shot and its assets."""

    normalized_assets = []
    for asset in assets:
        identifier = parse_identifier(_value(asset, "id"))
        media_id = _value(asset, "media_id")
        normalized_assets.append(
            {
                "id": str(identifier),
                "kind": _value(asset, "kind"),
                "name": _value(asset, "name"),
                "subject_id": (
                    str(_value(asset, "subject_id"))
                    if _value(asset, "subject_id") is not None
                    else None
                ),
                "subject": _subject(asset),
                "media_id": str(parse_identifier(media_id)) if media_id is not None else None,
            }
        )
    normalized_assets.sort(key=lambda item: int(item["id"]))
    return {
        "version": SHOT_CONTEXT_VERSION,
        "shot_id": str(parse_identifier(shot_id)),
        "workspace_id": str(workspace_id),
        "episode_id": str(episode_id),
        "shot": {
            "script": script,
            "duration_ms": duration_ms,
            **({"title": title} if title else {}),
            **({"shot_size": shot_size} if shot_size else {}),
            **({"details": dict(details)} if details else {}),
        },
        "assets": normalized_assets,
        **(
            {"reference_media_ids": list(map(str, reference_media_ids))}
            if reference_media_ids
            else {}
        ),
    }


def compute_shot_context_hash(**values) -> str:
    context = normalize_shot_context(**values)
    encoded = json.dumps(context, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()
