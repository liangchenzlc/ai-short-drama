def source_snapshot(step, run, now):
    """Project stable source identities for retained private/canvas candidates."""
    source = step["source"]
    return {
        "project_id": str(source["project_id"]),
        "workspace_id": source.get("workspace_id"),
        "episode_id": source.get("episode_id"),
        "source_row_version": source.get("source_row_version"),
        "target_kind": step["target_kind"],
        "target_id": str(step["target_id"]),
        "target_row_version": source.get("target_row_version"),
        "model_name": step.get("model_name") or run.config_snapshot.get("name"),
        "generated_at": now.isoformat(),
    }
