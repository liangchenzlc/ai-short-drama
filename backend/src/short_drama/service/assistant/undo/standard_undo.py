"""Field inverses use native writers and receipt-proven versions, never whole-object restores."""

from copy import deepcopy

from short_drama.core.exceptions import BusinessError
from short_drama.dao.assistant.undo.standard import StandardUndoDAO
from short_drama.schemas.creation.drafts.drafts import UserCreationDraftSave
from short_drama.schemas.creation.workspaces.changes import workbench_resource_key
from short_drama.service.assistant.undo.media_undo import _restore_image
from short_drama.service.assistant.undo.undo_chain import advance_snapshot
from short_drama.service.creation.assets.management.assets import AssetService
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.references.asset import ShotAssetService
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService
from short_drama.service.media.image_tools.adoption import image_adoption_state
from short_drama.service.projects.management.project import ProjectService


def consolidated_changes(values):
    result = {}
    for value in values:
        parent = deepcopy(value)
        nested = [*parent.pop("deleted_shots", []), *parent.pop("affected_shots", [])]
        parent_key = workbench_resource_key(parent)
        parent["requires"] = [workbench_resource_key(item) for item in nested]
        _merge_change(result, parent)
        for item in nested:
            _merge_change(result, {**item, "requires": [parent_key]})
    return result


def _merge_change(result, value):
    key = workbench_resource_key(value)
    if key not in result:
        result[key] = deepcopy(value)
        return
    saved = result[key]
    if saved["before"] is not None:
        for field, before in (value["before"] or {}).items():
            saved["before"].setdefault(field, deepcopy(before))
    saved["after"] = {**(saved["after"] or {}), **(value["after"] or {})}
    saved["requires"] = sorted(set(saved.get("requires", [])) | set(value.get("requires", [])))
    for field in ("collection", "target", "episode_id"):
        if field in value:
            saved[field] = deepcopy(value[field])


def native_state(session, project, workspace_id, change, expected):
    kind, identifier = change["kind"], change["id"]
    if kind == "generation_settings":
        purpose = (change.get("target") or {}).get("purpose") or change["after"]["purpose"]
        state = UserCreationDraftService(session).generation_settings_locked(
            project.id, workspace_id, purpose, int(identifier)
        )
        return {key: state.get(key) for key in expected}
    if kind == "project_name":
        row = project
    elif kind == "workspace_settings":
        row = WorkspaceSettingsService(session)._settings(project.id, workspace_id, writable=True)
    elif kind == "story":
        row = StoryDocumentService(session)._document(project.id, workspace_id, writable=True)
    else:
        row = StandardUndoDAO(session).row(
            workspace_id, kind, identifier, deleted=expected.get("deleted", False)
        )
    if row is None:
        return None
    if "image_groups" in expected:
        state = image_adoption_state(session, row, kind)
        return {key: state.get(key) for key in expected}
    state = {}
    for field in expected:
        if field == "deleted":
            state[field] = row.deleted_at is not None
        elif field == "archived":
            state[field] = row.archived_at is not None
        elif field == "asset_ids":
            state[field] = [
                str(value) for value in ProjectStoryboardService(session).dao.asset_ids(row.id)
            ]
        elif field in {"row_version", "shots_version", "subject_id"}:
            value = getattr(row, field)
            state[field] = str(value) if value is not None else None
        else:
            state[field] = deepcopy(getattr(row, field))
    return state


def preview_standard_change(service, project, operation, change, changes, receipts):
    session, wid = service.session, operation.result["workspace_id"]
    try:
        workspace = require_workspace(session, project.id, wid, writable=True)
        expected = advance_snapshot(change, receipts, operation.id)
        current = native_state(session, project, workspace.id, change, expected)
    except BusinessError:
        return "原工作台或资源已不可用", None, set()
    if current != expected:
        return "内容、关联或实体版本已有后续变化", current, set()
    requires = set(change.get("requires", []))
    collection = change.get("collection")
    if collection:
        peers = {
            key: item
            for key, item in changes.items()
            if item.get("collection", {}).get("kind") == collection["kind"]
            and (
                collection["kind"] == "episodes"
                or item.get("episode_id") == change.get("episode_id")
            )
        }
        expected_version = max(int(item["collection"]["after_version"]) for item in peers.values())
        actual_version = (
            workspace.episodes_version
            if collection["kind"] == "episodes"
            else StandardUndoDAO(session)
            .row(
                wid,
                "episode",
                change["episode_id"],
                deleted=bool(
                    (changes.get(f"episode:{change['episode_id']}") or {})
                    .get("after", {})
                    .get("deleted")
                ),
            )
            .shots_version
        )
        for receipt in receipts:
            for inverse in receipt.changes:
                proof = inverse.get("collection")
                if (
                    proof
                    and proof.get("kind") == collection["kind"]
                    and (
                        collection["kind"] == "episodes"
                        or inverse.get("episode_id") == change.get("episode_id")
                    )
                    and int(proof["before_version"]) == expected_version
                ):
                    expected_version = int(proof["after_version"])
        if actual_version != expected_version:
            return "原生集合已有后续新增、删除或排序", current, set()
        requires.update(peers.keys() - {workbench_resource_key(change)})
    if change["before"] is None:
        for kind, identifier in StandardUndoDAO(session).dependents(change["kind"], change["id"]):
            key = f"{kind}:{identifier}"
            related = changes.get(key)
            if related is None:
                return "存在未撤销的后续依赖", current, requires
            requires.add(key)
    return None, current, requires


def restore_standard_locked(service, project, operation, changes, selected):
    session, wid = service.session, operation.result["workspace_id"]
    workspace = require_workspace(session, project.id, wid, writable=True)
    chosen = [change for key, change in changes.items() if key in selected]
    before = {
        workbench_resource_key(change): native_state(session, project, wid, change, change["after"])
        for change in chosen
    }
    collection_before = {("episodes", None): workspace.episodes_version}
    for change in chosen:
        if change.get("episode_id") and change["kind"] == "shot":
            parent = changes.get(f"episode:{change['episode_id']}")
            episode = StandardUndoDAO(session).row(
                wid,
                "episode",
                change["episode_id"],
                deleted=bool(parent and parent["after"].get("deleted")),
            )
            collection_before["shots", change["episode_id"]] = episode.shots_version
    # Restore deleted parents before links; undo creations in reverse dependency order.
    ordered = sorted(
        reversed(chosen),
        key=lambda item: (
            {"episode": 0, "asset": 1, "shot": 2}.get(item["kind"], 3)
            if (item["after"] or {}).get("deleted") and item["before"] is not None
            else 3
        ),
    )
    for change in ordered:
        _restore_one(session, project, workspace, change)
    _restore_order(session, project, workspace, chosen)
    inverse, refs = [], []
    for change in chosen:
        kind = change["kind"]
        fields = dict(change["after"])
        if change["before"] is None:
            fields["archived" if kind == "subject" else "deleted"] = True
        after = (
            native_state(session, project, wid, change, fields)
            if kind != "generation_settings" or change["before"] is not None
            else {**fields, "row_version": None, "settings_version": None, "deleted": True}
        )
        item = {
            **{
                key: change[key]
                for key in ("kind", "id", "episode_id", "workspace_id", "project_id", "target")
                if key in change
            },
            "before": before[workbench_resource_key(change)],
            "after": after,
        }
        if change.get("collection"):
            collection_kind = change["collection"]["kind"]
            episode_id = change.get("episode_id") if collection_kind == "shots" else None
            version = (
                workspace.episodes_version
                if episode_id is None
                else EpisodeService(session)._episode(wid, episode_id).shots_version
            )
            item["collection"] = {
                "kind": collection_kind,
                "before_version": str(collection_before[collection_kind, episode_id]),
                "after_version": str(version),
            }
        inverse.append(item)
        refs.append(
            {
                **{
                    key: change[key]
                    for key in ("kind", "id", "episode_id", "target")
                    if key in change
                },
                "project_id": str(project.id),
                "workspace_id": str(wid),
                "status": "deleted" if after is None or after.get("deleted") else "restored",
                "row_version": after.get("row_version") if after else None,
            }
        )
    return inverse, refs


def _restore_one(session, project, workspace, change):
    kind, identifier, before = change["kind"], int(change["id"]), change["before"]
    if kind == "generation_settings":
        purpose = change["target"]["purpose"]
        service = UserCreationDraftService(session)
        if before is None:
            service.remove_for_scope_locked(project.id, workspace.id, purpose, identifier)
        else:
            service.save_for_scope_locked(
                project.id,
                workspace.id,
                purpose,
                identifier,
                {
                    **{
                        key: value
                        for key, value in before.items()
                        if key in UserCreationDraftSave.model_fields and key != "row_version"
                    },
                    "row_version": int(
                        service.generation_settings_locked(
                            project.id, workspace.id, purpose, identifier
                        )["row_version"]
                    ),
                },
            )
        return
    if kind == "project_name":
        ProjectService(session).rename_locked(project, before["name"])
        return
    if kind == "workspace_settings":
        service = WorkspaceSettingsService(session)
        row = service._settings(project.id, workspace.id, writable=True)
    elif kind == "story":
        service = StoryDocumentService(session)
        row = service._document(project.id, workspace.id, writable=True)
    else:
        row = StandardUndoDAO(session).row(
            workspace.id, kind, identifier, deleted=change["after"].get("deleted", False)
        )
    if "image_groups" in change["after"]:
        _restore_image(session, row, kind, before)
        return
    if before is None:
        if kind == "subject":
            SubjectService(session).patch_locked(
                row, {"archived": True}, row_version=row.row_version
            )
        elif kind == "asset":
            AssetLibraryService(session).delete_locked(
                row, AssetLibraryService(session).library.active_shot_links(row)
            )
        elif kind == "episode":
            EpisodeService(session).delete_locked(
                workspace,
                row,
                row_version=row.row_version,
                episodes_version=workspace.episodes_version,
            )
        else:
            shots = ProjectStoryboardService(session)
            creation, episode = shots._scope(
                project.id, workspace.id, row.episode_id, for_update=True
            )
            shots.delete_locked(creation, episode, row)
        return
    if change["after"].get("deleted"):
        if kind == "episode":
            EpisodeService(session).restore_locked(workspace, row, before["position"])
        elif kind == "asset":
            AssetLibraryService(session).restore_locked(row)
        else:
            shots = ProjectStoryboardService(session)
            creation, episode = shots._scope(
                project.id, workspace.id, row.episode_id, for_update=True
            )
            shots.restore_locked(
                creation,
                episode,
                row,
                position=before.get("position", row.position),
                asset_ids=list(map(int, before["asset_ids"])),
            )
    fields = {
        key: value
        for key, value in before.items()
        if key not in {"row_version", "shots_version", "deleted", "position", "asset_ids"}
    }
    if fields:
        match kind:
            case "workspace_settings":
                service.apply_fields_locked(row, fields)
            case "story":
                service.patch_locked(row, fields, row_version=row.row_version)
            case "subject":
                SubjectService(session).patch_locked(row, fields, row_version=row.row_version)
            case "asset":
                fields = {
                    key: int(value) if key == "subject_id" and value is not None else value
                    for key, value in fields.items()
                }
                AssetService(session).apply_patch_locked(row, fields, row.row_version)
            case "episode":
                EpisodeService(session).patch_locked(
                    row, fields, row_version=row.row_version, change_source="assistant"
                )
            case "shot":
                ProjectStoryboardService(session).apply_patch_locked(
                    row, fields, row_version=row.row_version
                )
    if kind == "shot" and "asset_ids" in before and not change["after"].get("deleted"):
        ShotAssetService(session).replace_locked(
            row, list(map(int, before["asset_ids"])), row_version=row.row_version
        )
    return


def _restore_order(session, project, workspace, changes):
    episodes = [
        change
        for change in changes
        if change["kind"] == "episode" and change["before"] and "position" in change["before"]
    ]
    if episodes:
        service = EpisodeService(session)
        rows = service.dao.ordered_for_update(workspace.id)
        positions = {int(change["id"]): change["before"]["position"] for change in episodes}
        identifiers = [
            row.id for row in sorted(rows, key=lambda row: positions.get(row.id, row.position))
        ]
        service.reorder_locked(
            workspace, rows, episode_ids=identifiers, episodes_version=workspace.episodes_version
        )
    for episode_id in {change.get("episode_id") for change in changes if change["kind"] == "shot"}:
        shots = [
            change
            for change in changes
            if change["kind"] == "shot"
            and change.get("episode_id") == episode_id
            and change["before"]
            and "position" in change["before"]
        ]
        if not shots:
            continue
        service = ProjectStoryboardService(session)
        creation, episode = service._scope(project.id, workspace.id, episode_id, for_update=True)
        rows = service.dao.list_active_for_update(project.id, episode.id)
        positions = {int(change["id"]): change["before"]["position"] for change in shots}
        identifiers = [
            row.id for row in sorted(rows, key=lambda row: positions.get(row.id, row.position))
        ]
        service.reorder_locked(
            creation, episode, {"shot_ids": identifiers, "shots_version": episode.shots_version}
        )
