import hashlib
import json


def creative_name(name: str) -> str:
    value = name.strip()
    return "" if value in {"未命名资产", "未命名素材", "未命名分镜", "未命名镜头"} else value


def image_subject_content(subject: dict | None) -> dict:
    if not subject:
        return {}
    return {
        key: value
        for key, value in {
            "name": creative_name(subject["name"]),
            "summary": subject.get("summary"),
            "description": subject.get("description"),
            "profile": {k: v for k, v in subject["profile"].items() if v},
        }.items()
        if value
    }


def subject_content(subject) -> dict | None:
    if subject is None:
        return None
    return {
        "id": str(subject.id),
        "kind": subject.kind,
        "name": subject.name,
        "summary": subject.summary,
        "description": subject.description,
        "profile": dict(subject.profile),
    }


def asset_image_content(asset) -> dict:
    return {
        "kind": asset.kind,
        "name": asset.name,
        "subject_id": str(asset.subject_id) if asset.subject_id is not None else None,
        "subject": subject_content(asset.subject),
    }


def asset_image_content_hash(content: dict) -> str:
    encoded = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def asset_image_stale_reason(asset, request: dict) -> str | None:
    source = request.get("source") or {}
    if source.get("scene") != "asset_image":
        return None
    if str(source.get("asset_id")) != str(asset.id):
        return "source_mismatch"
    snapshot = request.get("source_snapshot") or {}
    if not snapshot.get("asset_content_hash"):
        return "snapshot_missing"
    if snapshot["asset_content_hash"] != asset_image_content_hash(asset_image_content(asset)):
        return "content_changed"
    return None
