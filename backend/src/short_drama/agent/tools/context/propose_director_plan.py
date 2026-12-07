from short_drama.agent.task.director import DIRECTOR_PROPOSAL_TOOL, propose_locked
from short_drama.agent.tools.contracts import ToolDescription
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.schemas.assistant.tasks.director import DirectorProposal


def invoke_locked(
    session,
    conversation,
    task,
    operation,
    values,
    settings,
    *,
    state,
    tool_lookup,
    resource_prepared=None,
):
    return propose_locked(session, conversation, task, operation, values, state)


SPEC = runtime_spec(
    DIRECTOR_PROPOSAL_TOOL,
    ToolDescription(
        purpose="保存待审阅的拍摄计划或定点修改计划中的镜头。",
        usage=(
            "短剧拆镜前先读取目标分集剧本；首次提初稿传 shots，修订已有计划传 edits。"
            "镜头标题只写动作或画面（不加镜号），只改用户要求的镜头和字段；不直接建分镜或生图。"
        ),
        recovery="返回镜头 ID、版本及是否待审；草稿修改支持撤销，版本过期时请用户核对后再改。",
        example=(
            '{"episode_id":"301","shots":[{"title":"雨夜推门","action":"主角推开旧站铁门",'
            '"duration_seconds":3,"reason":"建立悬疑开场"}]}'
        ),
    ).render(),
    DirectorProposal,
    invoke_locked,
    effect="context",
    child_allowed=False,
    skill_state=True,
)
