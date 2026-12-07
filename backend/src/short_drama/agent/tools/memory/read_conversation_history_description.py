from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="按消息序号 seq 分段读取当前主会话中未被遗忘的历史对话。",
    usage="上下文不足以确认用户早先明确要求时调用；不视作授权扩展，不读其他会话或子任务。",
    recovery="只读并受遗忘过滤与预算限制；长内容按 next 游标续读，缺失消息勿凭摘要臆造。",
    example='{"from_seq":1,"limit":20,"character_offset":0,"character_limit":4000}',
).render()
