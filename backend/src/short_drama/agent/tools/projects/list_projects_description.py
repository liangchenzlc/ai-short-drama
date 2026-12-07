from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="分页查找当前账号或令牌可访问的项目列表。",
    usage="用户未指定目标项目 ID 时用于定位真实 project_id；勿按名称猜测 ID。",
    recovery="返回项目摘要、模式与分页位置；空列表表示授权范围内无匹配项目。",
    example='{"query":"第一个项目","offset":0,"limit":20}',
).render()
