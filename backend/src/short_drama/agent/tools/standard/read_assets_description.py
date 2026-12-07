from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="分页读取获准标准项目的素材目录及其当前版本。",
    usage="写入或关联素材前确认真实素材 ID 与 row_version；勿用名称或媒体 ID 代替素材 ID。",
    recovery="返回素材列表、row_version 与分页信息；空结果先核对筛选条件与授权范围。",
    example=(
        '{"project_id":"375104027219726336","workspace_id":"375104027219726337",'
        '"offset":0,"limit":20}'
    ),
).render()
