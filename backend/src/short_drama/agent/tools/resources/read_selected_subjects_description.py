from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取用户明确选入当前任务的主体冻结快照与正文。",
    usage="需要核实已选分集、素材、分镜或画布节点的字段与版本时调用；不越界读取未选邻接对象。",
    recovery="只读冻结快照并返回分页游标；无匹配主体时先核对任务上下文中的真实 subject_key。",
    example=(
        '{"ids":["subject:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"],'
        '"character_offset":0,"character_limit":4000}'
    ),
).render()
