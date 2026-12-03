"""Stable subject identities and bounded projections for task snapshots."""

from short_drama.schemas.creation.workspaces.changes import workbench_key, workbench_resource_key
from short_drama.utils.json_digest import digest


def subject_key(
    project_id,
    source_kind,
    source_id,
    kind,
    identifier,
    *,
    workspace_id=None,
    purpose=None,
    field=None,
    selection=None,
):
    identity = [str(project_id), source_kind, str(source_id), kind, str(identifier)]
    if workspace_id is not None:
        identity.append(str(workspace_id))
    if purpose is not None:
        identity.append(purpose)
    if field is not None:
        identity.append(field)
    if selection is not None:
        identity.extend((selection.start, selection.end))
    return "subject:" + digest(identity)


def snapshot_subjects(snapshot):
    if not snapshot:
        return []
    return snapshot["subjects"]


def eligible_snapshot(snapshot, restricted):
    if not snapshot:
        return snapshot
    return {
        **snapshot,
        "subjects": [
            item
            for item in snapshot_subjects(snapshot)
            if int(item.get("carried_source_message_id", "0")) not in restricted
        ],
    }


def subject_catalog(snapshot):
    return [
        {
            k: v
            for k, v in item.items()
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
        for item in snapshot_subjects(snapshot)
    ]


def subject_memory_keys(snapshot):
    return {
        f"{item['project_id']}:{item['source_id']}:"
        + (f"{item['workspace_id']}:" if item.get("workspace_id") is not None else "")
        + workbench_resource_key(item)
        for item in snapshot_subjects(snapshot)
    }


def visible_result_reference(reference: dict, scope_keys: set[str]) -> bool:
    suffix = (
        workbench_key("node", reference.get("id"))
        if reference.get("kind") == "canvas_node"
        else workbench_resource_key(reference)
    )
    return any(key.endswith(f":{suffix}") for key in scope_keys)
