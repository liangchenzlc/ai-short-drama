from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="等待先前已受理的媒体任务进入可返回结果的状态。",
    when_to_use="下一步依赖生成结果，且已经持有提交回执中的 generation_id 时调用。",
    avoid="不要猜测生成身份；不要用等待工具代替提交或重试生成。",
    prerequisites="generation_ids 直接取自原媒体提交回执；重复 ID 无效。已终止任务可直接返回。",
    effect="可能挂起当前 Run 等待异步事件；不会提交任务、重新计费或改变媒体输入。",
    returns=(
        "返回生成状态、已保存的候选、是否已设主图及结果引用。"
        "partial 表示部分图片已保存；needs_review 表示原请求待核实，不是生成失败，不得重新提交。"
    ),
    recovery="等待被中断后沿原 generation_ids 再次等待或查询状态；不要创建新提交来恢复原等待。",
    example='{"generation_ids":["375104027219726500"]}',
).render()
