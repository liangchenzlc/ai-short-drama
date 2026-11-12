"""Reverse native media bindings while retaining generated files and immutable history."""

from typing import Any

from sqlalchemy import select

from short_drama.core.exceptions import BusinessError, Conflict, WorkflowError
from short_drama.domain import Asset, Project
from short_drama.domain.assistant.operations.media import AgentMediaRequest
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.domain.creation.sound.voices.voices import CharacterVoice
from short_drama.schemas.base import UINT64_MAX
from short_drama.service.assistant.operations.image import image_adoption_state, image_target
from short_drama.service.assistant.operations.shot_video import _video_state
from short_drama.service.assistant.operations.voice import voice_binding_state
from short_drama.service.assistant.undo.undo_chain import (
    advance_snapshot,
    advance_target_version,
)
from short_drama.service.creation.storyboard.videos.video import ShotVideoService
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.service.media.image_tools.adoption import media_target_identity


def _video_history_change(change):
    """Only the current stable-target/history snapshot can reach a video writer."""
    states = (change.get("before"), change.get("after"))
    return all(
        isinstance(state, dict)
        and all(
            state.get(key) is not None
            for key in ("workspace_id", "episode_id", "shot_id", "row_version")
        )
        and "video" in state
        and (state["video"] is None or set(state["video"]) == {"id", "media_id"})
        for state in states
    )


def preview_media_change(
    service: Any,
    project: Project,
    operation: AgentOperation,
    change: dict[str, Any],
    receipts: list,
) -> tuple[str | None, dict[str, Any] | None, set[str]]:
    session, owner = service.session, service._actor().user_id
    kind = "asset" if change["kind"] == "character_voice" else change["kind"]
    try:
        _project, row = image_target(session, owner, project.id, kind, change["id"], lock=True)
    except BusinessError:
        return "原媒体目标已不可用", None, set()
    role = change.get("media_role")
    if role in {"image", "video"} or change["kind"] == "character_voice":
        identity = media_target_identity(row, kind)
        if any(
            any((change.get(side) or {}).get(key) != value for key, value in identity.items())
            for side in ("before", "after")
        ):
            return "媒体回执缺少原工作台或分集目标证明", None, set()
    if change["kind"] == "character_voice":
        current = voice_binding_state(session, project.id, row.id, lock=True)
        version = change.get("target_version")
        if version is None:
            intent = session.scalar(
                select(AgentMediaRequest).where(
                    AgentMediaRequest.operation_id == operation.id,
                    AgentMediaRequest.media_kind == "audio",
                    AgentMediaRequest.frozen_target["id"].as_string() == str(row.id),
                )
            )
            version = (intent.frozen_target if intent else {}).get("row_version")
        if version is not None:
            version = advance_target_version(version, change, receipts)
        if version is None or str(row.row_version) != version:
            return (
                "角色正文或版本已有后续变化",
                {**current, "target_version": str(row.row_version)},
                set(),
            )
        exhausted = int(current["row_version"]) == UINT64_MAX
    elif role == "image":
        current = image_adoption_state(session, row, kind)
        if "image_groups" not in (change.get("before") or {}):
            return "旧图片回执缺少图片组差异，不能安全回退", current, set()
        exhausted = row.row_version == UINT64_MAX or any(
            int(group["primary_version"]) == UINT64_MAX
            for group in current["image_groups"].values()
        )
    elif role == "video" and kind == "shot":
        if not _video_history_change(change):
            return "旧视频撤销回执已停用，请从镜头视频历史重新选用", None, set()
        current = _video_state(session, row)
        binding = change["before"]["video"]
        previous = (
            ShotVideoService(session).dao.for_shot(row.id, video_id=int(binding["id"]))
            if binding
            else None
        )
        if binding and (previous is None or str(previous.media_id) != binding["media_id"]):
            return "原视频历史已不可用", current, set()
        exhausted = row.row_version == UINT64_MAX
    else:
        return "旧媒体回执缺少可证明的采用差异", None, set()
    if current != advance_snapshot(change, receipts, operation.id):
        return "媒体绑定、图片组或版本已有后续变化", current, set()
    if exhausted:
        return "媒体目标或作品版本已达到上限", current, set()
    return None, current, set()


def _restore_image(session, row, kind, before):
    native = ImageGroupService(session)
    media_id = before["media_id"] if kind == "asset" else (before["image"] or {}).get("media_id")
    if media_id is None:
        native.remove_current_locked(kind, row, row_version=row.row_version)
        return
    active = next(
        ((key, value) for key, value in before["image_groups"].items() if value["is_current"]),
        None,
    )
    if active is None:
        raise Conflict("原主图缺少图片组和图位证明")
    group = native._require(native.model, int(active[0]))
    if (group.asset_id if kind == "asset" else group.shot_id) != row.id:
        raise Conflict("原主图图片组不属于此目标")
    item = next(
        (
            item
            for item in native.groups.items(group.id, lock=True)
            if item.output_index == active[1]["primary_index"] and str(item.media_id) == media_id
        ),
        None,
    )
    if item is None:
        raise Conflict("原主图图位已不可用")
    native.primary_locked(
        group.id,
        {
            "item_id": item.id,
            "expected_primary_version": group.primary_version,
            "expected_item_version": item.item_version,
            "expected_target_version": row.row_version,
        },
    )


def restore_media_locked(
    service: Any,
    project: Project,
    changes: dict[str, dict[str, Any]],
    selected: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    session, owner = service.session, service._actor().user_id
    if any(
        changes[key].get("media_role") == "video" and not _video_history_change(changes[key])
        for key in selected
    ):
        raise WorkflowError(
            "video_undo_deferred", "旧视频撤销回执已停用，请从视频历史重新选用", 409
        )
    inverse, refs = [], []
    for key in sorted(selected):
        change, role = changes[key], changes[key].get("media_role")
        kind = "asset" if change["kind"] == "character_voice" else change["kind"]
        _project, row = image_target(session, owner, project.id, kind, change["id"], lock=True)
        native = ImageGroupService(session)
        native.target(kind, row.id)
        before = change["before"]
        if change["kind"] == "character_voice":
            snapshot = voice_binding_state(session, project.id, row.id, lock=True)
            binding = session.get(CharacterVoice, (project.id, row.id), with_for_update=True)
            if binding is None:
                raise Conflict("角色音色绑定已不可用")
            if before["media_id"] is not None:
                native._validate_media(int(before["media_id"]), "audio")
            binding.record_id = int(before["record_id"]) if before["record_id"] else None
            binding.media_id = int(before["media_id"]) if before["media_id"] else None
            binding.row_version += 1
            session.flush()
            after = voice_binding_state(session, project.id, row.id, lock=True)
            ref = {
                "voice_version": after["row_version"],
                "record_id": after["record_id"],
                "media_id": after["media_id"],
                "media_role": "character_voice",
                "media_kind": "audio",
            }
        else:
            snapshot = (
                image_adoption_state(session, row, kind)
                if role == "image"
                else _video_state(session, row)
            )
            if role == "image":
                _restore_image(session, row, kind, before)
            else:
                videos = ShotVideoService(session)
                if before["video"] is None:
                    videos.withdraw_current_locked(row, row_version=row.row_version)
                else:
                    videos.select_current_locked(
                        row, before["video"]["id"], row_version=row.row_version
                    )
            if role == "image":
                after = image_adoption_state(session, row, kind)
                active = next(
                    (
                        (identifier, group)
                        for identifier, group in after["image_groups"].items()
                        if group["is_current"]
                    ),
                    None,
                )
                primary = (
                    next(
                        (
                            item
                            for item in native.groups.items(int(active[0]), lock=True)
                            if item.output_index == active[1]["primary_index"]
                        ),
                        None,
                    )
                    if active
                    else None
                )
                ref = {
                    "image_group_id": active[0] if active else None,
                    "image_slot_id": str(primary.id) if primary else None,
                    "primary_version": active[1]["primary_version"] if active else None,
                    "item_version": str(primary.item_version) if primary else None,
                }
            else:
                after, ref = _video_state(session, row), {}
            media = (
                after.get("media_id")
                if kind == "asset"
                else (after["image" if role == "image" else "video"] or {}).get("media_id")
            )
            ref.update(media_id=media, media_kind=role)
        inverse.append(
            {
                "kind": change["kind"],
                "id": change["id"],
                "before": snapshot,
                "after": after,
                **({"media_role": role} if role else {}),
            }
        )
        refs.append(
            {
                "kind": kind,
                "id": str(row.id),
                "project_id": str(project.id),
                **media_target_identity(row, kind),
                "name": row.name if isinstance(row, Asset) else row.title,
                "row_version": str(row.row_version),
                "status": "updated",
                **ref,
            }
        )
    return inverse, refs
