"""V3 subject snapshots, independent from the legacy whole-document context protocol."""

import json
from copy import deepcopy
from types import SimpleNamespace

from sqlalchemy import select

from short_drama.agent.context.subjects import snapshot_subjects, subject_catalog, subject_key
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.assistant.context.context import AssistantContextDAO
from short_drama.dao.creation.drafts.drafts import UserCreationDraftDAO
from short_drama.dao.media.image_groups.groups import ImageGroupDAO
from short_drama.domain import ShotDialogue
from short_drama.domain.canvas.document.canvas import CanvasNodeUserState
from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
from short_drama.service.assistant.context.context import _asset, _freeze_node_media, _shot
from short_drama.service.assistant.operations.dialogue import sound_line_state
from short_drama.service.assistant.operations.image import freeze_image_catalog
from short_drama.service.assistant.operations.voice import voice_binding_state
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.utils.json_digest import digest

NODE_FIELDS = frozenset(
    "content richText storageKey mimeType durationMs nodeRole characterName characterAliases "
    "characterDefinition workflowTitle workflowDescription".split()
)
MAX_SNAPSHOT_BYTES = 1024 * 1024
NATIVE_FIELDS = {
    "workspace": (
        "origin source_text format planned_episode_count target_episode_duration_seconds "
        "aspect_ratio genre visual_style audience_gender audience_age"
    ).split(),
    "story": "logline synopsis world_background global_outline".split(),
    "episode": "position title outline script shots_version".split(),
    "subject": "kind name summary description profile archived_at".split(),
    "generation_settings": (
        "model_config_id input_text image_settings reference_media_ids "
        "video_settings video_references source_version"
    ).split(),
}


def _project(dao, owner, project_id, source_kind):
    project = dao.project(int(project_id))
    if (
        project is None
        or project.owner_user_id != owner
        or project.archived_at is not None
        or project.workspace_mode != ("infinite_canvas" if source_kind == "canvas" else "standard")
    ):
        raise NotFound("参考作品不存在或无权访问")
    return project


def _group_target(dao, project_id, group):
    target = (
        dao.asset(project_id, group.asset_id)
        if group.asset_id is not None
        else dao.shot(project_id, group.shot_id)
    )
    if target is None:
        raise NotFound("图片组的所属主体已删除或不再可访问")


def _slot_fields(row):
    return {
        "id": str(row.id),
        "output_index": row.output_index,
        "item_version": str(row.item_version),
        "media_id": str(row.media_id) if row.media_id else None,
    }


def _current(
    dao,
    owner,
    reference,
    *,
    sound_binding=None,
    resolved_settings=None,
    include_current_images=False,
):
    """Read only the selected object; layout and unrelated objects are not content versions."""
    project = (
        _project(dao, owner, reference.project_id, reference.source_kind)
        if resolved_settings is None
        else resolved_settings[0]
    )
    project_id = project.id
    if reference.source_kind == "project" and resolved_settings is None:
        require_workspace(dao.session, project_id, reference.workspace_id)
    content_revision, media_ids, write_versions, voice_binding = None, [], None, None
    location = {
        "project_id": str(project_id),
        "kind": reference.kind,
        "id": reference.id,
        **({"workspace_id": str(reference.workspace_id)} if reference.workspace_id else {}),
        **({"episode_id": str(reference.episode_id)} if reference.episode_id else {}),
        **({"purpose": reference.purpose} if reference.purpose else {}),
        **({"canvas_id": reference.source_id} if reference.kind == "node" else {}),
    }
    if reference.kind in NATIVE_FIELDS:
        row = (
            dao.native_subject(
                reference.workspace_id, reference.kind, int(reference.id), owner, reference.purpose
            )
            if resolved_settings is None
            else resolved_settings[2]
        )
        if row is None:
            raise NotFound("已选对象不存在或不属于此工作台")
        if reference.kind == "generation_settings":
            parent = (
                UserCreationDraftDAO(dao.session).object_for_scope(
                    project_id, reference.workspace_id, int(reference.id), reference.purpose
                )
                if resolved_settings is None
                else resolved_settings[1]
            )
            if parent is None or reference.episode_id != getattr(parent, "episode_id", None):
                raise NotFound("生成设置的父对象不属于此工作台或剧集")
        fields = {field: deepcopy(getattr(row, field)) for field in NATIVE_FIELDS[reference.kind]}
        if reference.kind == "subject":
            fields["archived"] = fields.pop("archived_at") is not None
        if reference.field:
            text = fields[reference.field]
            span = reference.selection
            if span and text[span.start : span.end] != span.text:
                raise WorkflowError("assistant_context_changed", "正文选区已变化，请重新选择", 409)
            if reference.kind != "subject":
                fields = {reference.field: span.text if span else text}
        if reference.kind == "generation_settings":
            fields.update(
                row_version=str(row.row_version),
                settings_version=str(row.draft_version),
                source_version=str(row.source_version) if row.source_version else None,
            )
        revision = row.row_version
        name = (
            getattr(row, "name", None)
            or getattr(row, "title", None)
            or {
                "workspace": "作品设置",
                "story": "故事文档",
                "generation_settings": "生成设置",
            }.get(reference.kind, "分集")
        )
    elif reference.kind == "node":
        canvas = dao.canvas(project_id, reference.source_id)
        row = dao.canvas_node(canvas.id, reference.id) if canvas else None
        if row is None:
            raise NotFound("已选节点已删除或不再可访问")
        fields = {
            "type": row.kind,
            "title": row.content_json.get("title", ""),
            "metadata": {
                key: deepcopy(value)
                for key, value in row.content_json.get("metadata", {}).items()
                if key in NODE_FIELDS
                or row.kind == "script"
                and key in {"composerContent", "storyboard"}
            },
        }
        revision, content_revision = row.row_version, row.content_version
        private_revision = (
            dao.session.scalar(
                select(CanvasNodeUserState.row_version)
                .where(
                    CanvasNodeUserState.canvas_id == canvas.id,
                    CanvasNodeUserState.node_key == row.node_key,
                    CanvasNodeUserState.user_id == owner,
                )
                .with_for_update()
            )
            or 0
        )
        write_versions = {
            "row_version": str(revision),
            "private_revision": str(private_revision),
        }
        name = fields["title"] or row.node_key
    elif reference.kind == "sound_line":
        fields, sound_binding = sound_line_state(
            dao.session, project.id, (sound_binding or {}).get("assembly_id"), reference.id
        )
        revision = int(sound_binding["row_version"])
        name = f"{fields['character']} · {reference.id}"
        location.update(
            workspace_id=sound_binding["workspace_id"], assembly_id=sound_binding["assembly_id"]
        )
        if str(reference.workspace_id) != sound_binding["workspace_id"]:
            raise NotFound("声音台词不属于此工作台")
    elif reference.kind in {"asset", "shot"}:
        row = (dao.asset if reference.kind == "asset" else dao.shot)(project_id, int(reference.id))
        if row is None:
            raise NotFound("已选主体已删除或不再可访问")
        if row.workspace_id != reference.workspace_id or reference.episode_id != getattr(
            row, "episode_id", None
        ):
            raise NotFound("已选主体不属于此工作台或剧集")
        fields = (_asset if reference.kind == "asset" else _shot)(row)
        for key in ("kind", "id", "revision"):
            fields.pop(key)
        if reference.kind == "shot":
            dialogue = dao.session.get(ShotDialogue, row.id)
            fields["dialogue"] = {
                "row_version": str(dialogue.row_version) if dialogue else "0",
                "document": deepcopy(dialogue.document)
                if dialogue
                else {"lines": [], "reviewed": False},
            }
        elif row.kind == "character":
            voice_binding = voice_binding_state(dao.session, project.id, row.id, lock=True)
            fields["voice"] = {key: voice_binding[key] for key in ("row_version", "media_id")}
        revision = row.row_version
        name = row.name if reference.kind == "asset" else row.title or f"分镜 {row.position}"
        if include_current_images and (
            media_id := ImageGroupService(dao.session).current_media(reference.kind, row)
        ):
            media_ids = [media_id]
    else:
        slot = dao.image_slot(int(reference.id)) if reference.kind == "image_slot" else None
        group_id = slot.group_id if slot else int(reference.id)
        group = dao.image_group(project_id, group_id)
        if group is None or reference.kind == "image_slot" and slot is None:
            raise NotFound("已选图片组或图位不存在或无权访问")
        _group_target(dao, project_id, group)
        parent = (dao.asset if group.asset_id else dao.shot)(
            project_id, group.asset_id or group.shot_id
        )
        if parent.workspace_id != reference.workspace_id or reference.episode_id != getattr(
            parent, "episode_id", None
        ):
            raise NotFound("图片组不属于此工作台或剧集")
        location.update(
            kind="asset" if group.asset_id is not None else "shot",
            id=str(group.asset_id or group.shot_id),
            image_group_id=str(group.id),
            **({"image_slot_id": str(slot.id)} if slot else {}),
        )
        if slot is not None:
            fields = {"group_id": str(group.id), **_slot_fields(slot)}
            revision = slot.item_version
            name = f"图片组 {group.id} · 图位 {slot.output_index}"
            media_ids = [slot.media_id] if slot.media_id else []
        else:
            slots = ImageGroupDAO(dao.session).items(group.id, lock=True)
            fields = {
                "target_kind": "asset" if group.asset_id is not None else "shot",
                "target_id": str(group.asset_id or group.shot_id),
                "expected_count": group.expected_count,
                "status": group.status,
                "primary_index": group.primary_index,
                "primary_version": str(group.primary_version),
                "items": [_slot_fields(item) for item in slots],
            }
            revision = group.primary_version
            name = f"图片组 {group.id}"
            media_ids = [
                item.media_id
                for item in slots
                if item.output_index == group.primary_index and item.media_id
            ]
    return (
        project,
        row if reference.kind == "node" else None,
        {
            "fields": fields,
            "revision": str(revision),
            "content_revision": str(content_revision) if content_revision is not None else None,
            "name": name,
            "checksum": digest(
                {"fields": fields, "private_revision": write_versions["private_revision"]}
            )
            if write_versions
            else digest({"fields": fields, "sound_binding": sound_binding})
            if sound_binding
            else digest(fields),
            "source_location": location,
            **({"write_versions": write_versions} if write_versions else {}),
            **({"voice_binding": voice_binding} if voice_binding else {}),
            **({"sound_binding": sound_binding} if sound_binding else {}),
        },
        media_ids,
    )


def freeze_subject(
    dao,
    owner,
    reference,
    *,
    resolved_settings=None,
    include_current_images=False,
    latest_field=False,
):
    project, node, current, media_ids = _current(
        dao,
        owner,
        reference,
        resolved_settings=resolved_settings,
        include_current_images=include_current_images,
    )
    expected = (
        reference.content_revision if reference.content_revision is not None else reference.revision
    )
    actual = (
        current["content_revision"]
        if reference.content_revision is not None
        else current["revision"]
    )
    if not (latest_field and reference.field and not reference.selection) and (
        actual != str(expected)
        or reference.checksum is not None
        and reference.checksum != current["checksum"]
    ):
        raise WorkflowError("assistant_context_changed", "主体版本已变化，请核对后重新选入", 409)
    identity = reference.model_dump(
        mode="json", exclude={"revision", "content_revision", "checksum"}
    )
    key = subject_key(
        project.id,
        reference.source_kind,
        reference.source_id,
        reference.kind,
        reference.id,
        workspace_id=reference.workspace_id,
        purpose=reference.purpose,
        field=reference.field,
        selection=reference.selection,
    )
    media = []
    if node is not None:
        if frozen := _freeze_node_media(dao, project.id, node):
            media.append(frozen)
    for media_id in media_ids:
        frozen = _freeze_node_media(
            dao,
            project.id,
            SimpleNamespace(
                kind="image",
                node_key=reference.id,
                content_json={"metadata": {"storageKey": f"resource:{media_id}"}},
            ),
        )
        media.append(frozen)
    for item in media:
        item["id"] = f"{key}:media:{item['media_id']}"
    result = {
        **identity,
        **current,
        "subject_key": key,
        "project_name": project.name,
        "allowed_fields": sorted(current["fields"]),
        "media": media,
    }
    # 主体及图位版本仍需稳定，纯选入不能在会话锁后再请求作品写锁。
    if catalog := freeze_image_catalog(
        dao.session, owner, project.id, reference.kind, reference.id, lock=True, lock_project=False
    ):
        result["image_catalog"] = catalog
    result["snapshot_id"] = digest(result)
    return result


def freeze_selection(
    session, owner, selection, previous, *, include_current_images=False, latest_field=False
):
    existing = {item["subject_key"]: item for item in snapshot_subjects(previous)}
    if any(key not in existing for key in selection.retain_keys):
        raise WorkflowError("selection_required", "只能保留本任务真实存在的主体引用", 409)
    result = [deepcopy(existing[key]) for key in selection.retain_keys]
    dao = AssistantContextDAO(session)
    for reference in selection.subjects:
        result.append(
            freeze_subject(
                dao,
                owner,
                reference,
                include_current_images=include_current_images,
                latest_field=latest_field,
            )
        )
    if len({item["subject_key"] for item in result}) != len(result):
        raise WorkflowError("invalid_selection", "刷新主体时不能同时保留该主体的旧引用", 422)
    snapshot = {"schema_version": 2, "subjects": result}
    if len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise WorkflowError(
            "agent_context_too_large", "选入主体的快照合计超过 1 MiB，请缩小范围", 422
        )
    return snapshot if result else None


def selection_references(snapshot):
    return [{"type": "subject", **item} for item in subject_catalog(snapshot)]


def subject_directory(
    session, owner, project_id, kind, query, offset, limit, *, workspace_id=None, episode_id=None
):
    dao = AssistantContextDAO(session)
    project = _project(dao, owner, project_id, "canvas" if kind == "node" else "project")
    if kind != "node":
        if workspace_id is None:
            raise WorkflowError("assistant_target_incomplete", "主体目录需要明确工作台", 422)
        require_workspace(session, project.id, workspace_id)
    rows, total = dao.subject_directory(
        project.id, kind, query, offset, limit, workspace_id=workspace_id, episode_id=episode_id
    )
    items = []
    for row in rows:
        item = dict(row)
        if kind == "image_group":
            item["name"] = f"图片组 {row['id']}"
        elif kind == "image_slot":
            item["name"] = f"图片组 {item.pop('group_id')} · 图位 {item.pop('output_index')}"
        items.append(
            {
                **item,
                "id": str(item["id"]),
                "revision": str(item["revision"]),
                "content_revision": str(item["content_revision"])
                if item.get("content_revision")
                else None,
                "name": item.get("name") or ("未命名节点" if kind == "node" else "未命名分镜"),
                "project_id": str(project.id),
                "project_name": project.name,
                "kind": kind,
                "source_kind": "canvas" if kind == "node" else "project",
                "source_id": item.get("source_id", str(project.id)),
                "source_name": item.get("source_name", project.name),
            }
        )
    return {"items": items, "total": total, "offset": offset, "limit": limit}


def inspect_subjects(session, owner, references):
    dao = AssistantContextDAO(session)
    result = []
    for reference in references:
        _project_row, _node, current, _media_ids = _current(dao, owner, reference)
        result.append(
            {
                **reference.model_dump(mode="json"),
                "revision": current["revision"],
                "content_revision": current["content_revision"],
                "checksum": current["checksum"],
            }
        )
    return result


def selection_metadata(session, owner, snapshot):
    """Return availability and content hashes only; never replace the frozen body."""
    dao = AssistantContextDAO(session)
    result = []
    for subject in snapshot_subjects(snapshot):
        item = {
            k: v
            for k, v in subject.items()
            if k
            not in {
                "fields",
                "media",
                "write_versions",
                "image_catalog",
                "voice_binding",
                "sound_binding",
            }
        }
        try:
            reference = TaskSubjectReference.model_validate(
                {key: subject[key] for key in TaskSubjectReference.model_fields if key in subject}
            )
            _project_row, _node, current, _media_ids = _current(
                dao, owner, reference, sound_binding=subject.get("sound_binding")
            )
            item.update(
                availability="current" if current["checksum"] == subject["checksum"] else "changed",
                current_revision=current["revision"],
                current_content_revision=current["content_revision"],
                current_checksum=current["checksum"],
                source_location=current["source_location"],
            )
        except NotFound:
            item["availability"] = "unavailable"
        except WorkflowError as error:
            if error.code != "assistant_context_changed":
                raise
            item["availability"] = "changed"
        result.append(item)
    return result


def read_selected_snapshot(session, owner, snapshot, values):
    subjects = snapshot_subjects(snapshot)
    keys = {item["subject_key"]: item for item in subjects}
    requested = []
    for identifier in values.ids:
        matches = [
            item
            for item in subjects
            if item["subject_key"] == identifier or item["id"] == identifier
        ]
        if len(matches) != 1:
            raise WorkflowError(
                "selection_required", "请使用本任务目录中的唯一 subject_key 读取主体", 403
            )
        requested.append(matches[0]["subject_key"])
    if len(set(requested)) != len(requested):
        raise WorkflowError("invalid_tool_arguments", "主体引用不能重复", 422)
    requested = requested or list(keys)
    status = {item["subject_key"]: item for item in selection_metadata(session, owner, snapshot)}
    result, remaining, continuation = [], values.character_limit, None
    for index, key in enumerate(requested):
        subject = keys[key]
        if status[key]["availability"] == "unavailable":
            raise NotFound("已选主体已删除或不再可访问，请移除引用或重新选择")
        text = json.dumps(subject["fields"], ensure_ascii=False, sort_keys=True)
        offset = values.character_offset if index == 0 else 0
        content = text[offset : offset + remaining]
        end = min(offset + len(content), len(text))
        result.append(
            {
                **status[key],
                "content": content,
                "source_changed": status[key]["availability"] == "changed",
                "range": {"offset": offset, "length": len(content), "total": len(text)},
            }
        )
        remaining -= len(content)
        if end < len(text):
            continuation = {"ids": requested[index:], "character_offset": end}
            break
        if remaining == 0 and index + 1 < len(requested):
            continuation = {"ids": requested[index + 1 :], "character_offset": 0}
            break
    return {"subjects": result, "next": continuation}
