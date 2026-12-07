"""Read current native results while retaining the original receipt's source versions."""

import json

from short_drama.agent.context.subjects import snapshot_subjects
from short_drama.agent.tools.contracts import STANDARD_WRITE_TOOLS
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.assistant.tasks.task import AgentTaskDAO
from short_drama.domain import Project
from short_drama.schemas.creation.workspaces.changes import workbench_key, workbench_resource_key
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService


def native_result_locked(session, project_id, workspace_id, reference):
    kind, identifier = reference["kind"], reference["id"]
    match kind:
        case "project_name":
            project = session.get(Project, int(project_id))
            return {
                "id": str(project.id),
                "name": project.name,
                "row_version": str(project.row_version),
            }
        case "workspace_settings":
            result = WorkspaceSettingsService(session).get_locked(project_id, workspace_id)
        case "story":
            result = StoryDocumentService(session).get_locked(project_id, workspace_id)
        case "episode":
            result = EpisodeService(session).get_locked(project_id, workspace_id, identifier)
        case "subject":
            result = SubjectService(session).get_locked(project_id, workspace_id, identifier)
        case "asset":
            result = AssetLibraryService(session).get_locked(project_id, workspace_id, identifier)
        case "shot":
            result = ProjectStoryboardService(session).get_locked(
                project_id, workspace_id, reference["episode_id"], identifier
            )
        case "generation_settings":
            return UserCreationDraftService(session).generation_settings_locked(
                project_id, workspace_id, reference["target"]["purpose"], identifier
            )
        case _:
            raise NotFound("此成果不是原生工作台资源")
    return result.model_dump(mode="json") if hasattr(result, "model_dump") else result


def read_standard_results_locked(session, conversation, task, values, *, identity=None):
    prior = AgentTaskDAO(session).successful_operations(task.id, STANDARD_WRITE_TOOLS)
    operation = next((item for item in prior if item.id == values.operation_id), None)
    if operation is None:
        raise NotFound("本任务没有此成功的标准操作回执")
    if (operation.result or {}).get("already_applied"):
        original = operation.result["operation_id"]
        operation = next((item for item in prior if str(item.id) == original), None)
        if operation is None:
            raise NotFound("本任务的原始标准操作回执不可用")
    pid, wid = operation.result["project_id"], operation.result["workspace_id"]
    require_workspace(session, pid, wid)
    created = {
        workbench_resource_key(change)
        for item in prior
        for change in item.changes
        if change["before"] is None
    }
    selected = {
        workbench_key(
            "workspace_settings" if item["kind"] == "workspace" else item["kind"],
            item["id"],
            item.get("purpose"),
        )
        for item in snapshot_subjects(task.context_snapshot)
        if item["project_id"] == pid and item.get("workspace_id") == wid
    }
    if identity is not None:
        selected = {
            workbench_key("workspace_settings" if kind == "workspace" else kind, identifier)
            for kind, identifiers in identity.scope.allowed_subjects.items()
            for identifier in identifiers
        }
    refs = {
        workbench_resource_key(ref): ref
        for ref in operation.result_refs
        if (
            (
                identity.scope.standard_workspace_scope
                if identity is not None
                else task.effective_state.get("standard_workspace_scope")
            )
            or workbench_resource_key(ref) in created | selected
        )
    }
    requested = []
    for identifier in values.ids:
        matches = [key for key, ref in refs.items() if key == identifier or ref["id"] == identifier]
        if len(matches) != 1:
            raise WorkflowError(
                "assistant_result_scope",
                "成果身份不唯一或不在范围内，请使用带用途的 result_key",
                403,
            )
        requested.extend(matches)
    requested = requested or list(refs)
    if len(set(requested)) != len(requested):
        raise WorkflowError("invalid_tool_arguments", "成果引用不能重复", 422)
    if not requested or any(identifier not in refs for identifier in requested):
        raise WorkflowError("assistant_result_scope", "请求对象不在该保存批次的可读成果中", 403)
    results, remaining, continuation = [], values.character_limit, None
    for index, identifier in enumerate(requested):
        ref = refs[identifier]
        try:
            current = native_result_locked(session, pid, wid, ref)
        except NotFound:
            current = {"id": ref["id"], "deleted": True, "row_version": None}
        text = json.dumps(current, ensure_ascii=False, sort_keys=True)
        offset = values.character_offset if index == 0 else 0
        content = text[offset : offset + remaining]
        end = min(offset + len(content), len(text))
        current_revision = current.get("row_version")
        results.append(
            {
                "id": ref["id"],
                "result_key": identifier,
                "kind": ref["kind"],
                "project_id": pid,
                "workspace_id": wid,
                "row_version": ref.get("row_version"),
                "current_revision": current_revision,
                "source_changed": current_revision != ref.get("row_version"),
                "content": content,
                "range": {"offset": offset, "length": len(content), "total": len(text)},
            }
        )
        remaining -= len(content)
        if end < len(text) or remaining == 0 and index + 1 < len(requested):
            continuation = {
                "operation_id": str(operation.id),
                "ids": requested[index:] if end < len(text) else requested[index + 1 :],
                "character_offset": end if end < len(text) else 0,
            }
            break
    return {"operation_id": str(operation.id), "results": results, "next": continuation}
