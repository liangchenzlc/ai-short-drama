from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="查询本人在获准项目内已提交的媒体生成任务状态及产物引用。",
    usage="持有提交回执中的真实 generation_id 时只读查询；不创建、不重试任务，不猜测 ID。",
    recovery=(
        "返回交付终态与图组/媒体引用：仅 adopted 表示当前目标已采用，partial 表示部分保存；"
        "submitted/running 继续查或调用 wait_generation；needs_review 表示待核实，不可重提。"
    ),
    example='{"project_id":"375104027219726336","generation_ids":["375104027219726500"]}',
).render()
