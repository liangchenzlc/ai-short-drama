from short_drama.agent.tools.context.propose_subjects import NAME
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.schemas.creation.subjects.subject import SubjectCreate
from short_drama.service.assistant.operations.authorization import (
    require_assistant_capability_locked,
)
from short_drama.service.assistant.undo.undo import locked_source, source_project_id
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.workspaces.access import require_workspace


def adopt(service, operation_id, selected):
    session = service.session
    project_id = source_project_id(service, operation_id)
    if not project_id:
        raise NotFound("主体候选不存在")
    with service._transaction():
        conversation, task, operation = locked_source(service, operation_id, project_id)
        if operation.tool_name != NAME or operation.status != "succeeded":
            raise NotFound("主体候选不存在")
        result = operation.result
        indices = sorted(set(selected))
        if len(indices) != len(selected) or any(
            not 0 <= index < len(result["candidates"]) for index in indices
        ):
            raise WorkflowError("subject_candidate_scope", "只可选择本次真实候选", 422)
        if receipt := result.get("adoption"):
            if receipt["selected"] != indices:
                raise Conflict("这批候选已经处理")
            return receipt
        require_assistant_capability_locked(session, conversation.owner_user_id, "workbench_write")
        workspace = require_workspace(
            session, int(project_id), int(result["workspace_id"]), writable=True
        )
        subjects = SubjectService(session)
        created = [
            subjects.create_locked(
                workspace,
                SubjectCreate.model_validate(result["candidates"][index]["values"]).model_dump(),
            )
            for index in indices
        ]
        receipt = {
            "selected": indices,
            "workbench_change": {
                "account_id": str(conversation.owner_user_id),
                "project_id": str(project_id),
                "workspace_id": str(workspace.id),
                "source": {"kind": "request", "id": str(operation.id)},
                "resources": [
                    {
                        "kind": "subject",
                        "id": str(subject.id),
                        "action": "created",
                        "row_version": str(subject.row_version),
                    }
                    for subject in created
                ],
                "collections": [{"kind": "subjects"}],
            },
        }
        operation.result = {**result, "adoption": receipt}
        return receipt
