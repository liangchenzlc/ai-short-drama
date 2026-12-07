from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="释放当前任务中已完成阶段的自动 Skill 正文以回收上下文预算。",
    usage="仅用于 source=auto 的方法激活；不要释放用户手选方法，释放不会撤销已保存成果。",
    recovery="返回释放状态；无法释放时保留当前激活继续执行。",
    example='{"activation_id":"375104027219726700"}',
).render()
