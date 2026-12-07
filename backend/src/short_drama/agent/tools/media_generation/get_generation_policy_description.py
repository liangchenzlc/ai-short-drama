from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取当前账号的媒体生成开关及各媒体类型是否可执行。",
    usage="准备提交媒体生成前核对开关和配置策略；只读，无法修改开关或保证供应商成功。",
    recovery="返回实时开关与可用类型（短剧支持图片和分镜视频）；能力关闭时停止提交并说明限制。",
    example="{}",
).render()
