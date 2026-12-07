from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="等待已受理的媒体生成任务到达可交付状态。",
    usage="下一步依赖生成结果且持有提交回执的 generation_id 时调用；不提交新任务，不猜测 ID。",
    recovery=(
        "可能挂起运行等待异步回调；返回终态、候选与是否设主图。partial 需逐项核对，needs_review "
        "不可当失败重提；等待中断后沿原 generation_ids 重试或查询。"
    ),
    example='{"generation_ids":["375104027219726500"]}',
).render()
