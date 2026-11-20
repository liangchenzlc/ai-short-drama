from short_drama.agent.context.business_scope import assistant_invocation_locked
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.episode import EpisodeService


def describe_scope(session, conversation, task, operation):
    """Expose the same frozen identities and versions used by the write guard."""
    scope = assistant_invocation_locked(
        session, conversation, task, session.get(AgentRun, operation.run_id), operation
    ).scope
    snapshots = scope.subject_snapshots
    if task.execution_target["mode"] == "standard":
        target = scope.execution_target
        workspace = require_workspace(
            session, int(target["project_id"]), int(target["workspace_id"])
        )
        versions = {"episodes_version": str(workspace.episodes_version)}
        if target.get("episode_id") and target["episode_id"] in scope.allowed_subjects["episode"]:
            episode = EpisodeService(session).get_locked(
                workspace.project_id, workspace.id, target["episode_id"]
            )
            versions["shots_version"] = str(episode.shots_version)
        sound = next(
            (value["sound_binding"] for value in snapshots.values() if value.get("sound_binding")),
            None,
        )
        return {
            "available_queries": _available_queries(scope),
            "collection_versions": versions,
            "allowed_episodes": sorted(scope.allowed_subjects["episode"], key=int),
            "allowed_subjects": sorted(scope.allowed_subjects["subject"], key=int),
            "allowed_assets": [
                {"id": key, "row_version": snapshots[f"asset:{key}"]["revision"]}
                for key in sorted(scope.allowed_subjects["asset"], key=int)
            ],
            "allowed_shots": [
                {"id": key, "row_version": snapshots[f"shot:{key}"]["revision"]}
                for key in sorted(scope.allowed_subjects["shot"], key=int)
            ],
            "allowed_sound_lines": sorted(scope.allowed_subjects["sound_line"]),
            "sound_revision": {
                field: sound[field]
                for field in ("row_version", "assembly_version", "timeline_hash")
            }
            if sound
            else None,
        }
    return {
        "allowed_nodes": [
            {"id": key, **snapshots[f"canvas_node:{key}"]["write_versions"]}
            for key in sorted(scope.allowed_subjects["canvas_node"])
        ]
    }


def _available_queries(scope):
    from short_drama.schemas.assistant.operations.workspace import WORKSPACE_QUERY_KINDS

    if scope.standard_workspace_scope:
        return list(WORKSPACE_QUERY_KINDS)
    result = []
    if scope.allowed_subjects["workspace"] or scope.allowed_subjects["story"]:
        result.append("workspace_context")
    for kind in ("episode", "subject", "asset", "shot"):
        if scope.allowed_subjects[kind]:
            result.extend((f"{kind}s", kind))
    if scope.allowed_subjects["episode"]:
        result.extend(("shots", "shot"))
    if any(
        scope.allowed_subjects[kind] for kind in ("episode", "asset", "shot", "generation_settings")
    ):
        result.append("generation_settings")
    return list(dict.fromkeys(result))
