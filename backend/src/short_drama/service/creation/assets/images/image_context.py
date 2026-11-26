import hashlib
import json
import re

from short_drama.core.exceptions import WorkflowError
from short_drama.dao.creation.assets.management.library import AssetLibraryDAO

_REFERENCE_NUMBER = re.compile(r"@图片([0-9]+)")
_REFERENCE_GUIDANCE = {
    "character": "以该形态的外貌和造型为准。",
    "scene": "保持空间结构和固定陈设，按本镜要求选择机位。",
    "prop": "保持道具外形、结构与材质。",
}


def asset_reference_name(asset) -> str:
    name = asset.name
    subject = asset.subject.name if asset.kind == "character" and asset.subject else None
    if not subject or name == subject:
        return name
    if name.startswith(subject):
        form = re.fullmatch(r"\s*[-·]\s*(.+)", name[len(subject) :])
        if form:
            name = form[1]
    return f"{subject}-{name}"


def assets_by_reference_media(session, project_id, workspace_id, media_ids):
    return (
        AssetLibraryDAO(session).by_media_ids(project_id, workspace_id, media_ids)
        if media_ids
        else {}
    )


def mentions_image(text: str, index: int) -> bool:
    return str(index) in _REFERENCE_NUMBER.findall(text)


def validate_image_mentions(text: str, reference_count: int) -> None:
    available = {str(index) for index in range(1, reference_count + 1)}
    if any(order not in available for order in _REFERENCE_NUMBER.findall(text)):
        raise WorkflowError(
            "invalid_image_reference", "提示词中引用的图片未添加，请核对参考图", 422
        )


def asset_reference_notes(session, project_id, workspace_id, media_ids, *, subject_id=None):
    assets = assets_by_reference_media(session, project_id, workspace_id, media_ids)
    return [
        f"@图片{index}：{asset_reference_name(asset)}。"
        + (
            "只借用同一角色的脸、体型和稳定识别特征；使用当前形态的服装与状态。"
            if asset.kind == "character" and subject_id and asset.subject_id == subject_id
            else _REFERENCE_GUIDANCE[asset.kind]
        )
        for index, identifier in enumerate(media_ids, 1)
        if (asset := assets.get(str(identifier))) is not None
    ]


def creative_name(name: str) -> str:
    value = name.strip()
    unnamed = {"未命名资产", "未命名素材", "未命名形态", "未命名分镜", "未命名镜头"}
    return "" if value in unnamed else value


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
