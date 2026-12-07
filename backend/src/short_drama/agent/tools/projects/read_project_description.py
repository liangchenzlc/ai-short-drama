from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取单个获准项目的摘要信息与当前工作台 ID。",
    usage="仅用于核对项目基本信息与工作台入口；剧本、分镜和素材正文请用工作台读取工具。",
    recovery="项目不可访问时立即停止，不换猜测 ID 重试。",
    example='{"project_id":"375104027219726336"}',
).render()
