from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="把已激活 Skill 冻结 manifest 中的脚本或模板复制到沙箱工作副本目录。",
    usage=(
        "沙箱程序需读取 Skill 资料或运行脚本前先物化；仅接受已激活 Skill manifest 内的"
        "相对路径，不直接执行且不覆盖已有修改。"
    ),
    recovery="返回工作区路径与冻结 ResourceRef；路径不符时核对当前激活的资源清单。",
    example='{"activation_id":"375104027219726700","path":"assets/output-template.md"}',
).render()
