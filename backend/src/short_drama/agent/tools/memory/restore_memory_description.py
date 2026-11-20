from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="用新的明确用户指令恢复一条已遗忘记忆的原正文。",
    when_to_use="用户在遗忘之后明确要求重新记住原条目，且有真实遗忘回执和版本时调用。",
    avoid="不要仅凭历史自行恢复或猜测遗忘身份；新正文须在恢复后通过 update_memory 修改。",
    prerequisites=(
        "memory_id/content_version 来自真实遗忘操作回执；source_message_ids "
        "必须指向本任务已应用、晚于遗忘且明确要求恢复的新用户消息。"
    ),
    effect="恢复原正文并合并新来源；只有显式恢复才停用遗忘规则，失去授权的历史来源仍不可读。",
    returns="返回恢复后的记忆身份、新版本和状态，不返回来源正文或新正文。",
    recovery="版本冲突时重读当前记忆；没有新的用户来源时不要调用恢复。",
    example='{"memory_id":"375104027219726700","content_version":"3","source_message_ids":["375104027219726702"]}',
).render()
