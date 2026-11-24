from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="检索当前任务冻结的创作方法目录和内容版本。",
    when_to_use="任务需要某种创作流程或检查方法，且当前活动方法中没有对应 SOP 时调用。",
    avoid="搜索结果只有目录信息；不要声称已读取正文或已通过当前模式、工具依赖校验。",
    prerequisites=(
        "自动发现时用短关键词，多个目的分开查，如‘素材 角色’和‘分镜 镜头’；"
        "$方法名或 skill://slug 按目录的 id、名称或 slug 精确检索；"
        "offset/limit 用于目录分页。"
    ),
    effect="只读，不会自动激活 Skill 或增加方法正文上下文。",
    returns="返回匹配方法的名称、兼容模式、描述和 content_version。",
    recovery="无匹配时换具体查询；用确切名称和版本加载，兼容性与依赖由 load_skill 校验。",
    example='{"query":"分镜 镜头","offset":0,"limit":10}',
).render()
