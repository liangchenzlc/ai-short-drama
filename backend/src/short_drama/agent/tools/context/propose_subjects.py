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
    candidates: list[SubjectCandidate] = Field(max_length=30)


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
        purpose="从剧本提取角色、场景、道具候选，供用户勾选入库。",
        usage=(
            "先读取相关剧本和已有主体；同名同类已存在则跳过，无新候选也提交空列表。"
            "仅生成候选，不直接写入主体库或生成素材。"
        ),
        recovery="返回候选及原文来源供用户勾选；本轮已提交过候选时不重复调用。",
        example=(
            '{"candidates":[{"values":{"kind":"character","name":"林夏","summary":"冷静侦探"},'
            '"source":"第1集：林夏推开旧站铁门"}]}'
        ),
    ).render(),
    SubjectCandidates,
    invoke_locked,
    effect="context",
    child_allowed=False,
)
