from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="在当前执行范围内按需启用工具的完整参数定义。",
    when_to_use="动态工具目录有需要的工具，但当轮尚未提供其完整定义时。",
    avoid="不向用户请求启用或确认；已提供定义的工具直接调用，不反复启用。",
    prerequisites="names 必须使用当前工具目录中的准确名称，可一次启用多个工具。",
    effect="下一轮自动提供所选工具定义；不执行业务、不扩大授权，也不等待用户。",
    returns="返回启用名称；启用状态在当前范围内保留，子任务独立。",
    recovery="名称不可用时按最新目录修正后继续；不要要求用户解决内部工具选择。",
    example='{"names":["runtime__search_skills","runtime__load_skill"]}',
).render()
