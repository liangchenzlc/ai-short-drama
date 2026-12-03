from pydantic import Field
from sqlalchemy import select

from short_drama.agent.tools.contracts import ToolDescription
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.core.exceptions import Conflict
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.schemas.base import InputModel
from short_drama.schemas.creation.subjects.subject import SubjectCreate

NAME = "runtime__propose_subjects"


class SubjectCandidate(InputModel):
    values: SubjectCreate
    source: str = Field(min_length=1, max_length=500, description="对应的集名和原文依据。")


class SubjectCandidates(InputModel):
    candidates: list[SubjectCandidate] = Field(min_length=1, max_length=30)


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    if session.scalar(
        select(AgentOperation.id)
        .where(
            AgentOperation.task_id == task.id,
            AgentOperation.input_revision == operation.input_revision,
            AgentOperation.id != operation.id,
            AgentOperation.tool_name == NAME,
            AgentOperation.status == "succeeded",
        )
        .limit(1)
    ):
        raise Conflict("本轮主体候选已提交，等待用户选择")
    target = task.execution_target
    return {
        "project_id": target["project_id"],
        "workspace_id": target["workspace_id"],
        "candidates": [candidate.model_dump(mode="json") for candidate in values.candidates],
    }


SPEC = runtime_spec(
    NAME,
    ToolDescription(
        purpose="保存用户可勾选的角色、场景、道具候选。",
        when_to_use="用户明确要求从剧本提取主体。",
        avoid="不要直接新增主体或生成素材。",
        prerequisites="先读相关剧本和已有主体；同名同类已存在则跳过。",
        effect="仅保存待选候选，不写工作台。",
        returns="候选与其来源；等待用户勾选。",
        recovery="本轮已有候选时不要重复提交。",
    ).render(),
    SubjectCandidates,
    invoke_locked,
    effect="context",
    fixed=True,
    child_allowed=False,
)
