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
        purpose="保存待审阅的拍摄计划或定点修改指定镜头。",
        when_to_use="使用默认拍法或已读取选定的导演方法，要保存初版镜头或修改用户要求的镜头。",
        prerequisites=(
            "首次传 shots；修订传 edits 及镜头 ID 和版本；只改用户要求的镜头和字段。"
            "参考图只能来自已选目录。"
        ),
        effect=(
            "创建初版计划；要求待审或改已建分镜时只保存建议，其他草稿修改直接保存并可撤销。"
            "不授权、不生成媒体。"
        ),
        returns="报告镜头身份、版本及是否需要用户审阅。",
        avoid="镜头标题只写动作或画面，不加镜号（界面已显示）；不要改未选镜头、绕过确认或虚报生成成功。",
        recovery="版本过期时请用户核对，不扩展修改范围。",
    ).render(),
    DirectorProposal,
    invoke_locked,
    effect="context",
    fixed=True,
    child_allowed=False,
    skill_state=True,
)
