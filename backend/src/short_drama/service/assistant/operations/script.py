"""Explicit adoption of a frozen assistant script proposal; replay returns its receipt."""

from sqlalchemy import select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.schemas.assistant.operations.script import ScriptProposalRead
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.writing.script.documents import WritingVersion


def _load(service, operation_id):
    identifier = parse_identifier(operation_id)
    operation = service.session.get(AgentOperation, identifier)
    if operation is None:
        raise NotFound("剧本建议不存在")
    conversation, task = service._task(operation.task_id)
    operation = service.session.scalar(
        select(AgentOperation)
        .where(AgentOperation.id == identifier)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        operation.tool_name != "runtime__propose_script_patch"
        or operation.status != "succeeded"
        or not operation.changes
    ):
        raise NotFound("此操作没有可审阅的剧本建议")
    return conversation, task, operation, operation.changes[0]


def preview(service, operation_id):
    with service._transaction(read_only=True):
        _conversation, _task, operation, change = _load(service, operation_id)
        return ScriptProposalRead.model_validate(
            {
                **{
                    key: value
                    for key, value in change.items()
                    if key in ScriptProposalRead.model_fields
                },
                "before": change["before"]["content"],
                "after": change["after"]["content"],
                "operation_id": operation.id,
                "applied_version": (operation.result or {}).get("script_applied_version"),
            }
        ).model_dump(mode="json")


def apply(service, operation_id, payload):
    service._payload(WritingVersion, payload)
    with service._transaction():
        _load(service, operation_id)
        raise WorkflowError(
            "assistant_creation_tools_deferred",
            "创作助手正文采用本轮延期，请使用分集正文保存",
            409,
        )
