from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="新增、更新或遗忘跨会话长期记忆。",
    usage="仅记录用户明确表达的可复用偏好或稳定事实，或按要求修改/遗忘，不写入临时任务需求。",
    recovery="幂等提交并返回最新 memory 身份与版本；版本冲突先用 read_memory 核对后重试。",
    example=(
        '{"action":"remember","kind":"preference","memory_key":"dialogue_style",'
        '"title":"对白风格","content":"偏爱克制短句"}'
    ),
).render()
