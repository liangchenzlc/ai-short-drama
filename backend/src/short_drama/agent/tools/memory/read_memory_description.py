from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="浏览目录、关键词检索或按 ID 读取本人跨会话长期记忆正文。",
    usage="先用 catalog 或 search 获取真实 memory_id 与版本，再用 get 读取正文；勿猜测 ID。",
    recovery="只读且受单任务读取预算限制；版本变化按最新目录重读，超预算则基于已读信息作答。",
    example='{"mode":"search","query":"画风偏好","limit":10}',
).render()
