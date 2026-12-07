from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="检索当前任务冻结的创作方法（Skill）目录及内容版本。",
    usage="需要特定创作流程且当前未激活对应方法时检索；多目的分开查短关键词，精确查找用 $方法名。",
    recovery="只读目录不激活方法；按返回的准确 name 与 content_version 调用 load_skill。",
    example='{"query":"分镜 镜头","offset":0,"limit":10}',
).render()
