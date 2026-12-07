from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="在当前执行范围内按需启用延迟工具的完整参数定义。",
    usage=(
        "当 deferred_tools 目录有需要用到的工具但当轮尚未提供定义时调用，可一次启用多个；"
        "这是内部操作，不向用户确认，已就绪的工具直接调用勿重复启用。"
    ),
    recovery="下一轮自动获得完整定义，状态在当前 scope 保留；遇到无效名称按目录修正后继续。",
    example='{"names":["runtime__search_skills","runtime__load_skill"]}',
).render()
