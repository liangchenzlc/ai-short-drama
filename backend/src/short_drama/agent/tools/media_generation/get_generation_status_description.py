from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="查询本人在获准项目内已存在的媒体生成任务状态及产物引用。",
    when_to_use="已通过提交工具取得真实 generation_id，且需要核对任务进展或完成结果时调用。",
    avoid="不要传入猜测的任务 ID；不要用此工具创建、重试或重新提交任务。",
    prerequisites="project_id 和 generation_ids 来自原受理回执或之前的状态查询。",
    effect="只读，不会再次调用供应商或产生新生成费用。",
    returns=(
        "逐项返回 generation_status 与交付状态 submitted/running/candidate_available/"
        "adopted/adoption_conflict/partial/failed/cancelled/needs_review，以及图组、图位、媒体和目标定位引用；"
        "partial 表示只保存了部分结果，查看各 result_refs；"
        "只有 adopted 表示当前目标仍采用该结果，候选可用或生成成功不等于已采用。"
    ),
    recovery=(
        "状态仍为 submitted/running 时继续查询或调用 wait_generation；"
        "needs_review 表示原请求待核实，settled=false，不得当成失败重提。"
    ),
    example='{"project_id":"375104027219726336","generation_ids":["375104027219726500"]}',
).render()
