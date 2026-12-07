from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="将跨上下文压缩和跨轮续跑仍需保留的关键观察或有依据推断记入当前任务工作集。",
    usage=(
        "仅记录来自真实读取（含工作区查询、资源读取、沙盒 read_file/execute/grep）"
        "且影响后续未完成目标的关键事实；推断须标为 inference，source_quote 为可选摘录。"
    ),
    recovery="写入任务级工作集，不改作品和长期记忆；续跑同一任务时会自动继承。",
    example=(
        '{"operation_id":"375104027219726700","kind":"observation",'
        '"note":"第1集已完成草稿核对，待保存剧本与角色绑定。"}'
    ),
).render()
