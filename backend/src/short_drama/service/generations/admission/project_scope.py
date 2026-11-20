"""Current ownership and versions shared by image and video admission."""

from sqlalchemy import select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.base import BaseDAO
from short_drama.dao.creation.assets.management.library import AssetLibraryDAO
from short_drama.dao.creation.storyboard.management.storyboard import ProjectStoryboardDAO
from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
from short_drama.domain import Project, ProjectAssembly, ProjectSound
from short_drama.service.creation.workspaces.access import require_workspace

WORKSPACE_SCENES = frozenset(
    {
        "script_shots",
        "script_rewrite",
        "asset_image",
        "shot_image",
        "shot_video",
        "character_voice_design",
        "dialogue_audio",
        "dialogue_extract",
    }
)


def require_generation_source(session, source, *, writable=True):
    """Resolve only the frozen stable identity, with Project locked before ordinary reads."""
    scene = source.get("scene")
    if scene not in WORKSPACE_SCENES:
        if not source or scene in {
            "canvas_node",
            "canvas_model_test",
            "canvas_tool",
            "image_operation",
        }:
            return None
        raise WorkflowError("source_mismatch", "生成来源已不可用，请从当前工作台重新生成", 409)
    keys = ["project_id", "workspace_id", "row_version"]
    if scene in {"script_shots", "script_rewrite", "shot_image", "shot_video"}:
        keys.append("episode_id")
    if scene in {"asset_image", "character_voice_design"}:
        keys.append("asset_id")
    elif scene in {"shot_image", "shot_video"}:
        keys.append("shot_id")
    if any(source.get(key) is None for key in keys):
        raise WorkflowError("source_mismatch", "生成来源缺少稳定工作台或分集身份", 409)
    project_id, workspace_id = int(source["project_id"]), int(source["workspace_id"])
    project = BaseDAO(session, Project).get(project_id, for_update=True)
    if project is None or project.archived_at or project.workspace_mode != "standard":
        raise NotFound("生成目标作品不存在")
    require_workspace(session, project_id, workspace_id)
    if scene in {"asset_image", "character_voice_design"}:
        target = AssetLibraryDAO(session).link(
            project_id, workspace_id, int(source["asset_id"]), for_update=True
        )
    elif scene in {"dialogue_audio", "dialogue_extract"}:
        assembly = session.scalar(
            select(ProjectAssembly)
            .where(
                ProjectAssembly.project_id == project_id,
                ProjectAssembly.workspace_id == workspace_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        target = assembly
        if assembly is not None and scene == "dialogue_audio":
            target = session.get(
                ProjectSound, assembly.id, with_for_update=True, populate_existing=True
            )
    else:
        episode_id = int(source["episode_id"])
        target = EpisodeDAO(session).for_workspace(workspace_id, episode_id, for_update=True)
        if target is not None and scene in {"shot_image", "shot_video"}:
            target = ProjectStoryboardDAO(session).scoped_shot(
                project_id, workspace_id, episode_id, int(source["shot_id"]), for_update=True
            )
    if target is None:
        raise NotFound("生成来源不存在或已删除")
    if writable:
        require_workspace(session, project_id, workspace_id, writable=True)
    return project, target


def lock_media_project(session, project_id, owner):
    project = session.scalar(
        select(Project)
        .where(
            Project.id == int(project_id),
            Project.owner_user_id == owner,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if project is None or project.archived_at or project.workspace_mode != "standard":
        raise NotFound("媒体生成目标作品不存在或不再可访问")
    return project
