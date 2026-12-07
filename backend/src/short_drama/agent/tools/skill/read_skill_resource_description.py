from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取已激活 Skill 冻结 manifest 中指定的资料、模板、图片或脚本。",
    usage="Skill 正文要求参考某具体附件时调用；仅接受 manifest 列出的相对路径，不执行脚本。",
    recovery="只读并返回正文/图片及分页游标；路径不在 manifest 时核对当前激活的资源清单。",
    example=(
        '{"activation_id":"375104027219726700","path":"references/method.md",'
        '"offset":0,"limit":12000,"purpose":"核对分镜方法步骤"}'
    ),
).render()
