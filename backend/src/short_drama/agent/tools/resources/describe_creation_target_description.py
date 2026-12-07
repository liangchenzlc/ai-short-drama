from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="核对当前任务的冻结目标、集合版本、写入授权、可用媒体模型与保存批次目录。",
    usage=(
        "开始写入、生图或跨工具交接前确认目标身份、模型 ID 与 result_sources 时调用；"
        "不返回剧本或分镜正文。"
    ),
    recovery=(
        "返回冻结 target、集合版本、write_authorized（target 含 episode_id 时不可增删分集）、"
        "统一 models 列表及分页游标；无写入授权时停止写入并说明。"
    ),
    example='{"model_offset":0,"model_limit":10,"result_limit":10}',
).render()
