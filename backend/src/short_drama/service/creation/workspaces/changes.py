"""Project compact invalidations from committed native changes, never from read references."""

from short_drama.schemas.creation.workspaces.changes import WorkbenchChange

RESOURCE_KINDS = {
    "project_name",
    "workspace_settings",
    "story",
    "episode",
    "subject",
    "asset",
    "shot",
    "generation_settings",
}


def workbench_change(
    account_id, project_id, workspace_id, source_id, changes, *, generations=(), version=None
):
    resources, collections = {}, {}
    for change in changes:
        kind, identifier = change["kind"], str(change["id"])
        if kind not in RESOURCE_KINDS:
            continue
        before, after = change.get("before"), change.get("after") or {}
        episode_id = change.get("episode_id") or after.get("episode_id")
        resource = {
            "kind": kind,
            "id": identifier,
            "action": "deleted"
            if after.get("deleted")
            else "created"
            if before is None
            else "updated",
            **{
                key: after[key]
                for key in ("row_version", "settings_version")
                if after.get(key) is not None
            },
            **({"episode_id": str(episode_id)} if episode_id else {}),
        }
        if kind == "generation_settings":
            resource["target"] = change.get("target") or {
                "kind": "asset" if after["purpose"] == "asset_image" else "shot",
                "id": identifier,
                "purpose": after["purpose"],
            }
        resources[kind, identifier] = resource
        collection = change.get("collection")
        if collection:
            collection_episode = episode_id if collection["kind"] == "shots" else None
            collections[collection["kind"], collection_episode] = {
                "kind": collection["kind"],
                "version": collection["after_version"],
                **({"episode_id": str(collection_episode)} if collection_episode else {}),
            }
        elif (
            kind == "subject"
            or kind == "asset"
            and (before is None or after.get("deleted") or before.get("deleted") or "name" in after)
        ):
            collections[kind + "s", None] = {"kind": kind + "s"}
    return WorkbenchChange(
        account_id=account_id,
        project_id=project_id,
        workspace_id=workspace_id,
        source={"kind": "operation", "id": str(source_id), "version": version},
        resources=list(resources.values()),
        collections=list(collections.values()),
        generations=list(generations) or None,
    ).model_dump(mode="json", exclude_none=True)
