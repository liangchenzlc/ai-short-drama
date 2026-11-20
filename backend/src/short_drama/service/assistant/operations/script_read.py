"""Reject retired project-script references without guessing a current episode."""

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import Project
from short_drama.service.projects.management.project import ProjectService


def bound_document(session, target, reference, *, for_update=True):
    if not target or target.get("mode") != "standard" or not reference:
        raise WorkflowError("assistant_script_unbound", "请先引用当前剧本再进行剧本创作", 422)
    if str(target["project_id"]) != str(reference["project_id"]):
        raise WorkflowError("assistant_script_scope", "剧本引用不属于当前任务目标", 422)
    ProjectService(session)._require(Project, reference["project_id"], for_update=for_update)
    raise WorkflowError(
        "assistant_creation_tools_deferred",
        "创作助手正文引用本轮延期，请通过消息提供所需内容",
        409,
    )
